#import "../../include/macws_probe_listener.h"

int main(void) {
    @autoreleasepool {
        if (!geteuid()) return 1;
        static MacWSProbeEchoService *service;
        service = [MacWSProbeEchoService new];
        NSXPCListener *listener = NSXPCListener.serviceListener;
        listener.delegate = service;
        [listener resume];
    }
    return 0;
}
