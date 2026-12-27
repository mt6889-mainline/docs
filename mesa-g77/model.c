/* SPDX-License-Identifier: MIT */
#include <stdio.h>
#include <string.h>
#include "pan_model.h"
int main(void) {
    const struct pan_model *gpu = pan_get_model(0x90800011, 0, 9, 0);
    if (!gpu || strcmp(gpu->name, "Mali-G77") || strcmp(gpu->performance_counters, "G77") ||
        gpu->tilebuffer.color_size != 16384 || gpu->tilebuffer.z_size != 8192 ||
        pan_get_model(0x90800011, 1, 9, 0) || pan_get_model(0x90800010, 0, 9, 0) != gpu)
        return 1;
    char name[40];
    pan_model_device_name(name, sizeof(name), gpu, 9, "");
    puts(name);
    if (strcmp(name, "Mali-G77 MC9"))
        return 2;
    const unsigned ids[] = {0x90910000, 0x90930000, 0x92040000};
    for (unsigned i = 0; i < 3; i++) {
        const struct pan_model *g = pan_get_model(ids[i], 0, 4, 0);
        if (!g || strcmp(g->name, i == 2 ? "Mali-G68" : "Mali-G57"))
            return 3;
        puts(g->name);
    }
    return 0;
}
