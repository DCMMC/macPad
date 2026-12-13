// Read-only runtime inventory for the exact iPadOS MobileContainerManager ABI.
// This does not create, delete, or mutate containers.

#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <dlfcn.h>

static void PrintMethods(Class cls, BOOL classMethods) {
    Class owner = classMethods ? object_getClass(cls) : cls;
    unsigned int count = 0;
    Method *methods = class_copyMethodList(owner, &count);
    for (unsigned int index = 0; index < count; index++) {
        SEL selector = method_getName(methods[index]);
        const char *name = sel_getName(selector);
        if (!name) continue;
        if (strstr(name, "container") || strstr(name, "Container") ||
            strstr(name, "identifier") || strstr(name, "Identifier") ||
            strstr(name, "URL") || strstr(name, "url")) {
            printf("%c[%s %s] %s\n", classMethods ? '+' : '-',
                   class_getName(cls), name,
                   method_getTypeEncoding(methods[index]) ?: "");
        }
    }
    free(methods);
}

static void PrintContainerForIdentifier(const char *className,
                                        NSString *identifier) {
    Class cls = objc_getClass(className);
    SEL lookupSelector = sel_registerName("containerWithIdentifier:error:");
    SEL urlSelector = sel_registerName("url");
    Method lookupMethod = cls
        ? class_getClassMethod(cls, lookupSelector) : NULL;
    Method urlMethod = objc_getClass("MCMContainer")
        ? class_getInstanceMethod(objc_getClass("MCMContainer"), urlSelector)
        : NULL;
    if (!lookupMethod || !urlMethod) return;
    id (*lookup)(id, SEL, id, NSError **) =
        (id (*)(id, SEL, id, NSError **))method_getImplementation(lookupMethod);
    id (*url)(id, SEL) =
        (id (*)(id, SEL))method_getImplementation(urlMethod);
    NSError *error = nil;
    id container = lookup(cls, lookupSelector, identifier, &error);
    NSURL *containerURL = container ? url(container, urlSelector) : nil;
    printf("QUERY class=%s identifier=%s url=%s error-domain=%s error=%ld\n",
           className, identifier.UTF8String ?: "",
           containerURL.path.UTF8String ?: "",
           error.domain.UTF8String ?: "", (long)error.code);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        void *image = dlopen(
            "/System/Library/PrivateFrameworks/"
            "MobileContainerManager.framework/MobileContainerManager",
            RTLD_NOW);
        if (!image) {
            fprintf(stderr, "dlopen: %s\n", dlerror());
            return 1;
        }
        int count = objc_getClassList(NULL, 0);
        __unsafe_unretained Class *classes =
            (__unsafe_unretained Class *)calloc((size_t)count,
                                                 sizeof(*classes));
        if (!classes) return 2;
        count = objc_getClassList(classes, count);
        for (int index = 0; index < count; index++) {
            const char *name = class_getName(classes[index]);
            if (!name || strncmp(name, "MCM", 3) != 0) continue;
            if (!strstr(name, "Container")) continue;
            puts(name);
            PrintMethods(classes[index], YES);
            PrintMethods(classes[index], NO);
        }
        if (argc == 2) {
            NSString *identifier = [NSString stringWithUTF8String:argv[1]];
            PrintContainerForIdentifier("MCMPluginKitPluginContainer",
                                        identifier);
            PrintContainerForIdentifier("MCMPluginKitPluginDataContainer",
                                        identifier);
            PrintContainerForIdentifier("MCMAppContainer", identifier);
            PrintContainerForIdentifier("MCMAppDataContainer", identifier);
        }
        free(classes);
        dlclose(image);
    }
    return 0;
}
