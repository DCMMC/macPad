// -O2 -fobjc-arc -fblocks -framework Foundation -framework Metal
// Serialized integer compute and submission latency. This is not a rendering
// or app FPS test. The same MSL source runs on iOS and macOS.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <TargetConditionals.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>

enum { Words = 262144, Rounds = 256, Samples = 24, GroupSize = 128 };
static const uint64_t BudgetNS = 1500 * NSEC_PER_MSEC;
static NSString *const Kernel =
    @"#include <metal_stdlib>\n"
     "using namespace metal;\n"
     "kernel void mix32(device uint *out [[buffer(0)]],"
     "                 constant uint &rounds [[buffer(1)]],"
     "                 constant uint &tag [[buffer(2)]],"
     "                 uint i [[thread_position_in_grid]]) {"
     "    uint x = i + 1u;"
     "    for (uint j = 0; j < rounds; ++j)"
     "        x = (x ^ (x >> 13u)) * 1664525u + 1013904223u;"
     "    out[i] = x ^ tag;"
     "}";

static uint64_t nowNS(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
}

static int failure(const char *stage, NSError *error) {
    fprintf(stderr, "metal-probe: %s %s\n", stage,
            error.localizedDescription.UTF8String ?: "");
    return 1;
}

// Compute once outside timed submissions. Unique tags catch stale output.
static uint32_t reference[Words];
static uint32_t prepareReference(void) {
    uint32_t hash = 2166136261u;
    for (uint32_t i = 0; i < Words; ++i) {
        uint32_t x = i + 1u;
        for (unsigned j = 0; j < Rounds; ++j)
            x = (x ^ (x >> 13u)) * 1664525u + 1013904223u;
        reference[i] = x;
        hash = (hash ^ x) * 16777619u;
    }
    return hash;
}

static NSDictionary *timings(NSArray<NSNumber *> *values) {
    NSArray *sorted = [values sortedArrayUsingSelector:@selector(compare:)];
    NSUInteger count = sorted.count;
    return @{@"p50_ms": sorted[(count - 1) / 2],
             @"p95_ms": sorted[(95 * count + 99) / 100 - 1]};
}

static int run(void) {
    NSProcessInfo *info = NSProcessInfo.processInfo;
    NSProcessInfoThermalState initial = info.thermalState;
    if (initial >= NSProcessInfoThermalStateSerious) return failure("thermal", nil);
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    if (!device) return failure("no device", nil);
    NSError *error = nil;
    MTLCompileOptions *options = [MTLCompileOptions new];
    options.languageVersion = MTLLanguageVersion2_4;
    uint64_t setup = nowNS();
    id<MTLLibrary> library = [device newLibraryWithSource:Kernel options:options error:&error];
    if (!library) return failure("library", error);
    id<MTLFunction> function = [library newFunctionWithName:@"mix32"];
    if (!function) return failure("function", nil);
    id<MTLComputePipelineState> pipeline =
        [device newComputePipelineStateWithFunction:function error:&error];
    if (!pipeline) return failure("pipeline", error);
    double setupMS = (nowNS() - setup) / 1e6;
    if (pipeline.maxTotalThreadsPerThreadgroup < GroupSize)
        return failure("threadgroup size", nil);
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTLBuffer> output = [device newBufferWithLength:sizeof(reference)
                                              options:MTLResourceStorageModeShared];
    if (!queue || !output.contents) return failure("resources", nil);
    uint32_t hash = prepareReference();
    NSMutableArray *wall = [NSMutableArray array];
    NSMutableArray *gpu = [NSMutableArray array];
    const uint32_t rounds = Rounds;
    uint64_t start = nowNS();
    dispatch_time_t deadline = dispatch_time(DISPATCH_TIME_NOW, BudgetNS);
    for (uint32_t tag = 0; tag <= Samples; ++tag) {
        if (nowNS() - start >= BudgetNS) return failure("workload deadline", nil);
        if (info.thermalState >= NSProcessInfoThermalStateSerious)
            return failure("thermal", nil);
        id<MTLCommandBuffer> cmd = [queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [cmd computeCommandEncoder];
        if (!encoder) return failure("encoder", cmd.error);
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:output offset:0 atIndex:0];
        [encoder setBytes:&rounds length:sizeof(rounds) atIndex:1];
        [encoder setBytes:&tag length:sizeof(tag) atIndex:2];
        [encoder dispatchThreadgroups:MTLSizeMake(Words / GroupSize, 1, 1)
                threadsPerThreadgroup:MTLSizeMake(GroupSize, 1, 1)];
        [encoder endEncoding];
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        [cmd addCompletedHandler:^(id<MTLCommandBuffer> completed) {
            (void)completed;
            dispatch_semaphore_signal(done);
        }];
        uint64_t submit = nowNS();
        [cmd commit];
        if (dispatch_semaphore_wait(done, deadline)) return failure("completion deadline", nil);
        double elapsedMS = (nowNS() - submit) / 1e6;
        if (cmd.status != MTLCommandBufferStatusCompleted || cmd.error)
            return failure("completion", cmd.error);

        const uint32_t *actual = output.contents;
        for (uint32_t i = 0; i < Words; ++i) {
            if (actual[i] != (reference[i] ^ tag)) {
                fprintf(stderr, "metal-probe: mismatch tag=%u word=%u expected=%08x got=%08x\n",
                        tag, i, reference[i] ^ tag, actual[i]);
                return 1;
            }
        }
        if (!tag) continue;  // verified warm-up
        [wall addObject:@(elapsedMS)];
        double begin = cmd.GPUStartTime, end = cmd.GPUEndTime;
        if (begin > 0 && isfinite(end) && end > begin)
            [gpu addObject:@((end - begin) * 1000)];
    }
    uint64_t elapsed = nowNS() - start;
    if (elapsed >= BudgetNS) return failure("workload deadline", nil);
    NSDictionary *report = @{
        @"probe": @"mix32-v1", @"target": TARGET_OS_OSX ? @"macOS" : @"iOS",
        @"device": device.name, @"os": info.operatingSystemVersionString,
        @"thermal_start": @(initial), @"thermal_end": @(info.thermalState),
        @"words": @(Words), @"rounds": @(Rounds), @"group_size": @(GroupSize),
        @"samples": @(wall.count), @"verified_including_warmup": @(Samples + 1),
        @"reference_hash": [NSString stringWithFormat:@"%08x", hash],
        @"library_pipeline_ms": @(setupMS), @"workload_ms": @(elapsed / 1e6),
        @"commit_to_completion": timings(wall), @"gpu_samples": @(gpu.count),
        @"gpu": gpu.count == Samples ? timings(gpu) : NSNull.null
    };
    NSData *json = [NSJSONSerialization dataWithJSONObject:report options:0 error:&error];
    if (!json) return failure("report", error);
    fwrite(json.bytes, 1, json.length, stdout);
    putchar('\n');
    return 0;
}

int main(void) {
    @autoreleasepool { return run(); }
}
