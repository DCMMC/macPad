#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) return 3;
        NSError *error = nil;
        NSURL *url = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]];
        id<MTLLibrary> library = [device newLibraryWithURL:url error:&error];
        printf("Metal path=%s device=%s functions=%lu error=%s\n", argv[1],
               device.name.UTF8String, (unsigned long)library.functionNames.count,
               error.localizedDescription.UTF8String ?: "");
        fflush(stdout);
        if (!library) return 4;
        id<MTLFunction> kernel = [library newFunctionWithName:@"probe"];
        if (!kernel) return 5;
        id<MTLComputePipelineState> pipeline =
            [device newComputePipelineStateWithFunction:kernel error:&error];
        printf("AGX pipeline=%s error=%s\n", pipeline ? "created" : "failed",
               error.localizedDescription.UTF8String ?: "");
        fflush(stdout);
        if (!pipeline) return 6;
        id<MTLBuffer> buffer = [device newBufferWithLength:sizeof(uint32_t)
                                                 options:MTLResourceStorageModeShared];
        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> command = [queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
        if (!buffer || !encoder || !buffer.contents) return 7;
        uint32_t *result = buffer.contents;
        *result = 0;
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:buffer offset:0 atIndex:0];
        [encoder dispatchThreadgroups:MTLSizeMake(1, 1, 1)
                 threadsPerThreadgroup:MTLSizeMake(1, 1, 1)];
        [encoder endEncoding];
        [command commit];
        [command waitUntilCompleted];
        printf("AGX completion=%ld readback=%u error=%s\n",
               (long)command.status, *result,
               command.error.localizedDescription.UTF8String ?: "");
        return command.status == MTLCommandBufferStatusCompleted && *result == 42 ? 0 : 8;
    }
}
