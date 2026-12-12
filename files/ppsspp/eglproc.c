// PowerVR on the A133P ships EGL 1.4, whose eglGetProcAddress returns NULL for every core GLES function.
// PPSSPP's gl3stubInit loads GLES 3 through it, fails, and runs without GLES 3 (no depth blits, so games
// that share depth hit the unimplemented depth copy assert). Preload this to fall back to libGLESv2.
//
// Built by recipes/emulator/ppsspp.roux into libs/libeglproc.so
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stddef.h>

typedef void (*egl_proc_t)(void);
typedef egl_proc_t (*egl_get_proc_t)(const char *);

egl_proc_t eglGetProcAddress(const char *name) {
    static egl_get_proc_t real;
    static void *gles;

    if (!real) real = (egl_get_proc_t) dlsym(RTLD_NEXT, "eglGetProcAddress");

    egl_proc_t proc = real ? real(name) : NULL;
    if (proc || !name) return proc;

    if (!gles) gles = dlopen("libGLESv2.so.2", RTLD_NOW | RTLD_GLOBAL);
    if (!gles) gles = dlopen("libGLESv2.so", RTLD_NOW | RTLD_GLOBAL);
    return gles ? (egl_proc_t) dlsym(gles, name) : NULL;
}
