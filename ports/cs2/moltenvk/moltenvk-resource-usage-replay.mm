// Build with the same headers and defines as MVKCommandEncoderState.mm.
// Exercise the driver's exported helper and forward its actual declarations
// to Metal. The clear readback tests encoder completion, not game rendering.
#import <Metal/Metal.h>
#include "MVKCommandEncoderState.h"
#include <cstdio>

using Stage = MVKResourceUsageStages;
static unsigned calls;
static MTLResourceUsage lastUsage;
static Stage lastStage;

static void record(id<MTLCommandEncoder> encoder, id<MTLResource> resource,
                   MTLResourceUsage usage, Stage stage) {
    ++calls;
    lastUsage = usage;
    lastStage = stage;
    MTLRenderStages stages = stage == Stage::Vertex ? MTLRenderStageVertex :
                             stage == Stage::Fragment ? MTLRenderStageFragment :
                             MTLRenderStageVertex | MTLRenderStageFragment;
    [(id<MTLRenderCommandEncoder>)encoder useResource:resource usage:usage stages:stages];
}

int main() { @autoreleasepool {
    id<MTLDevice> gpu = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue = [gpu newCommandQueue];
    id<MTLBuffer> resource = [gpu newBufferWithLength:256 options:MTLResourceStorageModeShared];
    auto* desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                   width:1 height:1 mipmapped:NO];
    desc.storageMode = MTLStorageModeShared;
    desc.usage = MTLTextureUsageRenderTarget;
    id<MTLTexture> target = [gpu newTextureWithDescriptor:desc];
    if (!queue || !resource || !target) return 2;
    auto* pass = [MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture = target;
    pass.colorAttachments[0].loadAction = MTLLoadActionClear;
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    pass.colorAttachments[0].clearColor = MTLClearColorMake(0, 1, 0, 1);
    const MTLResourceUsage rw = MTLResourceUsageRead | MTLResourceUsageWrite;
    struct Case { const char* name; Stage first; bool writeFirst, writeSecond; };
    const Case cases[] = {
        {"vertex-write/fragment-read", Stage::Vertex, true, false},
        {"fragment-read/vertex-write", Stage::Fragment, false, true},
        {"fragment-write/vertex-read", Stage::Fragment, true, false},
        {"vertex-read/fragment-write", Stage::Vertex, false, true},
        {"read-only-after-reset", Stage::Vertex, false, false},
    };
    MVKUseResourceHelper helper;
    unsigned failures = 0;
    id<MTLCommandBuffer> commands = [queue commandBuffer];
    for (const auto& c : cases) {
        id<MTLRenderCommandEncoder> encoder = [commands renderCommandEncoderWithDescriptor:pass];
        if (!encoder) return 2;
        helper.reset();
        calls = 0;
        bool valid = !helper.covers(resource, Stage::Vertex, false)
                  && !helper.covers(resource, Stage::Fragment, false);
        Stage second = c.first == Stage::Vertex ? Stage::Fragment : Stage::Vertex;
        helper.addImmediate(resource, encoder, record, c.first, c.writeFirst);
        valid &= calls == 1 && lastStage == c.first
              && lastUsage == (c.writeFirst ? rw : MTLResourceUsageRead);
        helper.addImmediate(resource, encoder, record, second, c.writeSecond);
        helper.addImmediate(resource, encoder, record, c.first, c.writeFirst);
        bool writes = c.writeFirst || c.writeSecond;
        bool coversWrite = helper.covers(resource, Stage::All, true);
        valid &= calls == 2 && lastStage == Stage::All
              && lastUsage == (writes ? rw : MTLResourceUsageRead)
              && coversWrite == writes && helper.covers(resource, Stage::All, false);
        printf("%s calls=%u usage=%lu coversWrite=%d %s\n", c.name, calls,
               (unsigned long)lastUsage, coversWrite, valid ? "PASS" : "FAIL");
        if (!valid) ++failures;
        [encoder endEncoding];
    }
    [commands commit];
    [commands waitUntilCompleted];
    if (commands.status != MTLCommandBufferStatusCompleted) return 2;
    unsigned char pixel[4] = {};
    [target getBytes:pixel bytesPerRow:4 fromRegion:MTLRegionMake2D(0, 0, 1, 1) mipmapLevel:0];
    printf("Metal clear RGBA=%u,%u,%u,%u failures=%u\n", pixel[0], pixel[1], pixel[2], pixel[3], failures);
    [target release];
    [resource release];
    [queue release];
    [gpu release];
    if (pixel[0] || pixel[1] != 255 || pixel[2] || pixel[3] != 255) return 2;
    return failures ? 1 : 0;
} }
