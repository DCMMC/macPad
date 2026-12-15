#pragma once
#import <CoreImage/CoreImage.h>
#import <Metal/Metal.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Clamped step edges give a separable CPU reference, including a quadrant
// that requires both blur passes. Linear RGB avoids gamma-dependent values.
static int MacWSCheckBlurPixels(CIContext *context, unsigned radius) {
    enum { side = 128, rowBytes = side * 4 };
    uint8_t source[side * rowBytes], output[sizeof(source)] = {0};
    for (int y = 0; y < side; ++y) {
        for (int x = 0; x < side; ++x) {
            uint8_t *p = source + y * rowBytes + x * 4;
            p[0] = x >= side / 2 ? 255 : 0;
            p[1] = y >= side / 2 ? 255 : 0;
            p[2] = p[0] & p[1];
            p[3] = 255;
        }
    }
    fprintf(stderr, "CI-PROBE blur begin radius=%u size=%dx%d\n", radius, side, side);
    CGColorSpaceRef linear = CGColorSpaceCreateWithName(kCGColorSpaceLinearSRGB);
    if (!linear) return 8;
    CIImage *input = [CIImage imageWithBitmapData:[NSData dataWithBytes:source length:sizeof(source)]
        bytesPerRow:rowBytes size:CGSizeMake(side, side) format:kCIFormatRGBA8 colorSpace:linear];
    CIImage *blur = [[input imageByClampingToExtent] imageByApplyingFilter:@"CIGaussianBlur"
        withInputParameters:@{kCIInputRadiusKey:@(radius)}];
    if (blur) [context render:blur toBitmap:output rowBytes:rowBytes
        bounds:CGRectMake(0, 0, side, side) format:kCIFormatRGBA8 colorSpace:linear];
    CGColorSpaceRelease(linear);
    if (!blur) return 8;

    double edge[side] = {0}, weight = 0;
    int reach = 4 * (int)radius;
    for (int dx = -reach; dx <= reach; ++dx) {
        double t = (double)dx / radius;
        double w = exp(-0.5 * t * t);
        weight += w;
        for (int x = 0; x < side; ++x)
            if (x + dx >= side / 2) edge[x] += w;
    }
    for (int x = 0; x < side; ++x) edge[x] /= weight;
    unsigned opaque = 0, totalError = 0, maxError = 0;
    for (int y = 0; y < side; ++y) {
        for (int x = 0; x < side; ++x) {
            const uint8_t *p = output + y * rowBytes + x * 4;
            opaque += p[3] == 255;
            const double expected[] = {edge[x], edge[y], edge[x] * edge[y]};
            for (int c = 0; c < 3; ++c) {
                unsigned error = abs(p[c] - (int)lround(255 * expected[c]));
                totalError += error;
                if (error > maxError) maxError = error;
            }
        }
    }
    double meanError = (double)totalError / (side * side * 3);
    fprintf(stderr, "CI-PROBE blur radius=%u opaque=%u/%d max-error=%u mean-error=%.3f "
        "red-profile=%u,%u,%u\n", radius, opaque, side * side, maxError, meanError,
        output[(side / 2 - radius) * 4], output[side / 2 * 4], output[(side / 2 + radius) * 4]);
    // Allow a different Gaussian approximation across OS versions while
    // rejecting sharp edges, a missing pass, transparent or constant output.
    return opaque == side * side && maxError <= 12 && meanError <= 2.0 ? 0 : 4;
}

// No image input from callers. A single process per radius isolates crashes
// in the OS image processor and lets the caller bound the entire transaction.
static inline int MacWSVerifyImageFilter(const char *argument) {
    unsigned radius = 0;
    if (!strcmp(argument, "2")) radius = 2;
    else if (!strcmp(argument, "8")) radius = 8;
    else if (!strcmp(argument, "16")) radius = 16;
    else return 64;
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    if (!device) return 2;
    CIContext *context = [CIContext contextWithMTLDevice:device options:@{
        kCIContextCacheIntermediates:@NO, kCIContextName:@"MacWS bounded CI probe"
    }];
    if (!context) return 3;
    return MacWSCheckBlurPixels(context, radius);
}
