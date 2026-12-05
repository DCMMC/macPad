typedef unsigned int Uint32;
typedef unsigned long Uint64;
typedef unsigned char Boolean;
extern void *dlopen(const char *, int);
extern void *dlsym(void *, const char *);
extern char *dlerror(void);
extern int printf(const char *, ...);
extern int fflush(void *);
int run(int argc, char **argv)
{
    void *module = dlopen("libSDL3.so.0", 2);
    if (!module) { printf("SDL dlopen: %s\n", dlerror()); return 3; }
    Boolean (*init)(Uint32) = dlsym(module, "SDL_Init");
    void *(*create)(const char *, int, int, Uint64) = dlsym(module, "SDL_CreateWindow");
    const char *(*get_error)(void) = dlsym(module, "SDL_GetError");
    Boolean (*size)(void *, int *, int *) = dlsym(module, "SDL_GetWindowSizeInPixels");
    Boolean (*poll)(void *) = dlsym(module, "SDL_PollEvent");
    void (*delay)(Uint32) = dlsym(module, "SDL_Delay");
    void (*destroy)(void *) = dlsym(module, "SDL_DestroyWindow");
    void (*quit)(void) = dlsym(module, "SDL_Quit");
    if (!init || !create || !get_error || !size || !poll || !delay || !destroy || !quit) return 4;
    if (!init(0x20)) { printf("SDL_Init: %s\n", get_error()); fflush((void *)0); return 5; }
    const Uint64 flags = argc > 1 && argv[1][0] == 'v' ? 0x10000000 : 0;
    void *window = create("MacPad SDL Vulkan control", 400, 240, flags);
    if (!window) { printf("SDL_CreateWindow: %s\n", get_error()); fflush((void *)0); quit(); return 6; }
    int w = 0, h = 0;
    if (!size(window, &w, &h)) { printf("SDL_GetWindowSizeInPixels: %s\n", get_error()); return 7; }
    printf("SDL_WINDOW ready %dx%d\n", w, h);
    fflush((void *)0);
    for (int i = 0; i < 20; ++i) {
        union { Uint64 align; unsigned char bytes[128]; } event;
        while (poll(&event)) {}
        delay(50);
    }
    destroy(window);
    quit();
    return (w >= 400 && h >= 240) ? 42 : 8;
}
