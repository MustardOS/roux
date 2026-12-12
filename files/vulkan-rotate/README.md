# VK_LAYER_MUOS_rotate

An implicit Vulkan layer that turns `VK_KHR_display` output by `SDL_ROTATION`
quarter turns clockwise, for panels that cannot rotate a Vulkan surface
themselves (the MagicX Zero28's 480x640 panel reports the identity
transform only).

It does nothing unless `SDL_ROTATION` is set and not 0, so it can ship on every
platform. When it is set:

- display, mode and plane queries report the turned size, so a 480x640 panel
  is 640x480
- display surfaces are created at the panel's real size and remembered
- a swapchain on such a surface gets images of the turned size for the program,
  and the real swapchain is made at the panel's size
- each present draws the program's image turned onto the real image and
  presents that

This matches the GL rotation in the A133 SDL driver, which follows the same
variable. `MUOS_VULKAN_ROTATE_DISABLE=1` turns the layer off.

`rotate_spv.h` is generated from the shaders:

```
glslangValidator -V --vn rotate_vert_spv -o vert.h rotate.vert
glslangValidator -V --vn rotate_frag_spv -o frag.h rotate.frag
```

Join the two, keep a single `#pragma once` and drop the generator comments.
