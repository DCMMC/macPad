#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <stdio.h>
#include <stdlib.h>

static NSData *sourceBytes;
static NSURL *libraryURL;
static id<MTLLibrary> (*originalCompile)(id<MTLDevice>, SEL, NSString *,
                                         MTLCompileOptions *, NSError **) __attribute__((ns_returns_retained));

static id<MTLLibrary> Compile(id<MTLDevice> device, SEL selector,
                              NSString *source, MTLCompileOptions *options,
                              NSError **error) __attribute__((ns_returns_retained))
{
    NSData *data = [source dataUsingEncoding:NSUTF8StringEncoding];
    if ([data isEqualToData:sourceBytes]) {
        id<MTLLibrary> library = [device newLibraryWithURL:libraryURL error:error];
        fprintf(stderr, "MoltenVK command source replay: bytes=%lu functions=%lu result=%s\n",
                (unsigned long)data.length, (unsigned long)library.functionNames.count,
                library ? "loaded" : "failed");
        return library;
    }
    return originalCompile(device, selector, source, options, error);
}

int RunVulkanTrial(int argc, char **argv);

int main(int argc, char **argv)
{
    if (argc != 4) return 2;
    @autoreleasepool {
        sourceBytes = [NSData dataWithContentsOfFile:@(argv[2])];
        libraryURL = [NSURL fileURLWithPath:@(argv[3])];
        if (!sourceBytes || !libraryURL) return 3;
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        SEL selector = @selector(newLibraryWithSource:options:error:);
        Class deviceClass = object_getClass(device);
        Method method = class_getInstanceMethod(deviceClass, selector);
        if (!method) return 4;
        const char *types = method_getTypeEncoding(method);
        originalCompile = (void *)method_getImplementation(method);
        if (!class_addMethod(deviceClass, selector, (IMP)Compile, types))
            method_setImplementation(method, (IMP)Compile);
        return RunVulkanTrial(2, argv);
    }
}
