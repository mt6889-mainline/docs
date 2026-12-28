/* SPDX-License-Identifier: MIT */
#include <EGL/egl.h>
#include <EGL/eglext.h>
#ifdef DESKTOP_GL
#define GL_GLEXT_PROTOTYPES
#include <GL/gl.h>
#define API EGL_OPENGL_API
#define RENDERABLE EGL_OPENGL_BIT
#define SHADER_VERSION "#version 140\n"
#else
#include <GLES3/gl3.h>
#define API EGL_OPENGL_ES_API
#define RENDERABLE EGL_OPENGL_ES3_BIT
#define SHADER_VERSION "#version 300 es\n"
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x)                                                                                   \
    do {                                                                                           \
        if (!(x)) {                                                                                \
            fprintf(stderr, "failed %s (EGL %#x, GL %#x)\n", #x, eglGetError(), glGetError());     \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)

static GLuint compile(GLenum type, const char *src) {
    GLuint id = glCreateShader(type);
    glShaderSource(id, 1, &src, NULL);
    glCompileShader(id);
    GLint ok;
    glGetShaderiv(id, GL_COMPILE_STATUS, &ok);
    CHECK(ok);
    return id;
}

int main(int argc, char **argv) {
    int offline = argc == 2 && !strcmp(argv[1], "--record-only");
#ifdef __ANDROID__
    EGLDisplay d = eglGetDisplay(EGL_DEFAULT_DISPLAY);
#else
    EGLDisplay d = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, NULL, NULL);
#endif
    CHECK(eglInitialize(d, NULL, NULL));
    CHECK(eglBindAPI(API));
    EGLint attrs[] = {EGL_RENDERABLE_TYPE, RENDERABLE, EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                      EGL_RED_SIZE,        8,          EGL_GREEN_SIZE,   8,
                      EGL_BLUE_SIZE,       8,          EGL_NONE};
    EGLint pb[] = {EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE};
    EGLint version[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    EGLConfig config;
    EGLint n;
    CHECK(eglChooseConfig(d, attrs, &config, 1, &n) && n);
    EGLSurface surface = eglCreatePbufferSurface(d, config, pb);
    EGLContext ctx = eglCreateContext(d, config, EGL_NO_CONTEXT, version);
    CHECK(surface && ctx && eglMakeCurrent(d, surface, surface, ctx));
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    CHECK(renderer);
    printf("%s | %s\n", renderer, glGetString(GL_VERSION));
    CHECK(strstr(renderer, "Mali-G77 MC9"));
    GLuint vs = compile(GL_VERTEX_SHADER,
                        SHADER_VERSION "void main(){ vec2 v=vec2((gl_VertexID<<1)&2,gl_VertexID&2);"
                                       "gl_Position=vec4(2.0*v-1.0,0.0,1.0); }");
    GLuint fs = compile(GL_FRAGMENT_SHADER, SHADER_VERSION
                        "precision highp float; out vec4 c; void main(){ c=vec4(0,1,0,1); }");
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glLinkProgram(prog);
    GLint ok;
    glGetProgramiv(prog, GL_LINK_STATUS, &ok);
    CHECK(ok);
    glUseProgram(prog);
    GLuint vao;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    CHECK(glGetError() == GL_NO_ERROR);
    if (!offline) {
        unsigned char rgba[4] = {0};
        glReadPixels(8, 8, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
        CHECK(glGetError() == GL_NO_ERROR && !rgba[0] && rgba[1] == 255 && !rgba[2]);
    }
    glDeleteVertexArrays(1, &vao);
    glDeleteProgram(prog);
    glDeleteShader(fs);
    glDeleteShader(vs);
    eglMakeCurrent(d, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(d, ctx);
    eglDestroySurface(d, surface);
    eglTerminate(d);
    puts(offline ? "Draw recorded (no pixel check)" : "GL pixel readback passed");
    return 0;
}
