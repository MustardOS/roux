#include <pthread.h>
#include <stdlib.h>
#include <string.h>

#include <vulkan/vulkan.h>
#include <vulkan/vk_layer.h>

#include "rotate_spv.h"

#define EXPORT __attribute__((visibility("default")))
#define MAX_OBJECTS 16
#define MAX_IMAGES 8
#define MAX_QUEUES 16

typedef struct {
    void *key;
    VkInstance instance;
    int turns;
    PFN_vkGetInstanceProcAddr gipa;
    PFN_vkDestroyInstance DestroyInstance;
    PFN_vkGetPhysicalDeviceDisplayPropertiesKHR GetPhysicalDeviceDisplayPropertiesKHR;
    PFN_vkGetPhysicalDeviceDisplayProperties2KHR GetPhysicalDeviceDisplayProperties2KHR;
    PFN_vkGetDisplayModePropertiesKHR GetDisplayModePropertiesKHR;
    PFN_vkGetDisplayModeProperties2KHR GetDisplayModeProperties2KHR;
    PFN_vkGetDisplayPlaneCapabilitiesKHR GetDisplayPlaneCapabilitiesKHR;
    PFN_vkGetDisplayPlaneCapabilities2KHR GetDisplayPlaneCapabilities2KHR;
    PFN_vkCreateDisplayPlaneSurfaceKHR CreateDisplayPlaneSurfaceKHR;
    PFN_vkDestroySurfaceKHR DestroySurfaceKHR;
    PFN_vkGetPhysicalDeviceSurfaceCapabilitiesKHR GetPhysicalDeviceSurfaceCapabilitiesKHR;
    PFN_vkGetPhysicalDeviceSurfaceCapabilities2KHR GetPhysicalDeviceSurfaceCapabilities2KHR;
    PFN_vkGetPhysicalDeviceMemoryProperties GetPhysicalDeviceMemoryProperties;
    VkSurfaceKHR surfaces[MAX_OBJECTS];
} rot_instance;

typedef struct {
    void *key;
    VkDevice device;
    VkPhysicalDevice physical;
    rot_instance *inst;
    PFN_vkGetDeviceProcAddr gdpa;
    PFN_vkSetDeviceLoaderData set_loader_data;
    VkQueue queues[MAX_QUEUES];
    uint32_t queue_families[MAX_QUEUES];
#define DEVICE_FN(name) PFN_vk##name name;
#define DEVICE_FUNCTIONS                                                                                               \
    DEVICE_FN(DestroyDevice)                                                                                           \
    DEVICE_FN(GetDeviceQueue)                                                                                          \
    DEVICE_FN(GetDeviceQueue2)                                                                                         \
    DEVICE_FN(CreateSwapchainKHR)                                                                                      \
    DEVICE_FN(DestroySwapchainKHR)                                                                                     \
    DEVICE_FN(GetSwapchainImagesKHR)                                                                                   \
    DEVICE_FN(QueuePresentKHR)                                                                                         \
    DEVICE_FN(QueueSubmit)                                                                                             \
    DEVICE_FN(DeviceWaitIdle)                                                                                          \
    DEVICE_FN(CreateImage)                                                                                             \
    DEVICE_FN(DestroyImage)                                                                                            \
    DEVICE_FN(GetImageMemoryRequirements)                                                                              \
    DEVICE_FN(AllocateMemory)                                                                                          \
    DEVICE_FN(FreeMemory)                                                                                              \
    DEVICE_FN(BindImageMemory)                                                                                         \
    DEVICE_FN(CreateImageView)                                                                                         \
    DEVICE_FN(DestroyImageView)                                                                                        \
    DEVICE_FN(CreateRenderPass)                                                                                        \
    DEVICE_FN(DestroyRenderPass)                                                                                       \
    DEVICE_FN(CreateFramebuffer)                                                                                       \
    DEVICE_FN(DestroyFramebuffer)                                                                                      \
    DEVICE_FN(CreateShaderModule)                                                                                      \
    DEVICE_FN(DestroyShaderModule)                                                                                     \
    DEVICE_FN(CreatePipelineLayout)                                                                                    \
    DEVICE_FN(DestroyPipelineLayout)                                                                                   \
    DEVICE_FN(CreateGraphicsPipelines)                                                                                 \
    DEVICE_FN(DestroyPipeline)                                                                                         \
    DEVICE_FN(CreateDescriptorSetLayout)                                                                               \
    DEVICE_FN(DestroyDescriptorSetLayout)                                                                              \
    DEVICE_FN(CreateDescriptorPool)                                                                                    \
    DEVICE_FN(DestroyDescriptorPool)                                                                                   \
    DEVICE_FN(AllocateDescriptorSets)                                                                                  \
    DEVICE_FN(UpdateDescriptorSets)                                                                                    \
    DEVICE_FN(CreateSampler)                                                                                           \
    DEVICE_FN(DestroySampler)                                                                                          \
    DEVICE_FN(CreateCommandPool)                                                                                       \
    DEVICE_FN(DestroyCommandPool)                                                                                      \
    DEVICE_FN(AllocateCommandBuffers)                                                                                  \
    DEVICE_FN(BeginCommandBuffer)                                                                                      \
    DEVICE_FN(EndCommandBuffer)                                                                                        \
    DEVICE_FN(CmdPipelineBarrier)                                                                                      \
    DEVICE_FN(CmdBeginRenderPass)                                                                                      \
    DEVICE_FN(CmdEndRenderPass)                                                                                        \
    DEVICE_FN(CmdBindPipeline)                                                                                         \
    DEVICE_FN(CmdBindDescriptorSets)                                                                                   \
    DEVICE_FN(CmdPushConstants)                                                                                        \
    DEVICE_FN(CmdDraw)                                                                                                 \
    DEVICE_FN(CreateSemaphore)                                                                                         \
    DEVICE_FN(DestroySemaphore)                                                                                        \
    DEVICE_FN(CreateFence)                                                                                             \
    DEVICE_FN(DestroyFence)                                                                                            \
    DEVICE_FN(WaitForFences)                                                                                           \
    DEVICE_FN(ResetFences)
    DEVICE_FUNCTIONS
#undef DEVICE_FN
} rot_device;

typedef struct {
    VkSwapchainKHR swapchain;
    rot_device *dev;
    VkExtent2D extent;
    VkFormat format;
    uint32_t count;
    VkImage app_images[MAX_IMAGES];
    VkDeviceMemory app_memory[MAX_IMAGES];
    VkImageView app_views[MAX_IMAGES];
    VkImage real_images[MAX_IMAGES];
    VkImageView real_views[MAX_IMAGES];
    VkFramebuffer framebuffers[MAX_IMAGES];
    VkDescriptorSet sets[MAX_IMAGES];
    VkCommandBuffer commands[MAX_IMAGES];
    VkSemaphore done[MAX_IMAGES];
    VkFence fences[MAX_IMAGES];
    VkRenderPass render_pass;
    VkPipelineLayout layout;
    VkPipeline pipeline;
    VkDescriptorSetLayout set_layout;
    VkDescriptorPool pool;
    VkSampler sampler;
    VkCommandPool command_pool;
    uint32_t command_family;
    int recorded;
} rot_swapchain;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static rot_instance *instances[MAX_OBJECTS];
static rot_device *devices[MAX_OBJECTS];
static rot_swapchain *swapchains[MAX_OBJECTS];

static void *dispatch_key(const void *object) {
    return *(void *const *) object;
}

static rot_instance *find_instance(const void *object) {
    void *key = dispatch_key(object);
    rot_instance *found = NULL;
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS; i++) {
        if (instances[i] && instances[i]->key == key) found = instances[i];
    }
    pthread_mutex_unlock(&lock);
    return found;
}

static rot_device *find_device(const void *object) {
    void *key = dispatch_key(object);
    rot_device *found = NULL;
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS; i++) {
        if (devices[i] && devices[i]->key == key) found = devices[i];
    }
    pthread_mutex_unlock(&lock);
    return found;
}

static rot_swapchain *find_swapchain(VkSwapchainKHR swapchain) {
    rot_swapchain *found = NULL;
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS; i++) {
        if (swapchains[i] && swapchains[i]->swapchain == swapchain) found = swapchains[i];
    }
    pthread_mutex_unlock(&lock);
    return found;
}

static int store(void **table, void *item) {
    int stored = 0;
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS && !stored; i++) {
        if (!table[i]) {
            table[i] = item;
            stored = 1;
        }
    }
    pthread_mutex_unlock(&lock);
    return stored;
}

static void forget(void **table, void *item) {
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS; i++) {
        if (table[i] == item) table[i] = NULL;
    }
    pthread_mutex_unlock(&lock);
}

static int surface_turned(rot_instance *inst, VkSurfaceKHR surface) {
    int turned = 0;
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS; i++) {
        if (inst->surfaces[i] == surface) turned = 1;
    }
    pthread_mutex_unlock(&lock);
    return turned;
}

static void swap_extent(VkExtent2D *extent) {
    const uint32_t width = extent->width;
    extent->width = extent->height;
    extent->height = width;
}

static int read_turns(void) {
    const char *value = getenv("SDL_ROTATION");
    if (!value || !*value) return 0;
    return atoi(value) & 3;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_CreateInstance(const VkInstanceCreateInfo *info,
                                                         const VkAllocationCallbacks *allocator, VkInstance *instance) {
    VkLayerInstanceCreateInfo *link = (VkLayerInstanceCreateInfo *) info->pNext;
    while (link && !(link->sType == VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO && link->function == VK_LAYER_LINK_INFO)) {
        link = (VkLayerInstanceCreateInfo *) link->pNext;
    }
    if (!link) return VK_ERROR_INITIALIZATION_FAILED;

    PFN_vkGetInstanceProcAddr gipa = link->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;

    PFN_vkCreateInstance create = (PFN_vkCreateInstance) gipa(VK_NULL_HANDLE, "vkCreateInstance");
    VkResult result = create(info, allocator, instance);
    if (result != VK_SUCCESS) return result;

    rot_instance *inst = calloc(1, sizeof(*inst));
    if (!inst) return VK_SUCCESS;

    inst->key = dispatch_key(*instance);
    inst->instance = *instance;
    inst->turns = read_turns();
    inst->gipa = gipa;
#define INSTANCE_FN(name) inst->name = (PFN_vk##name) gipa(*instance, "vk" #name);
    INSTANCE_FN(DestroyInstance)
    INSTANCE_FN(GetPhysicalDeviceDisplayPropertiesKHR)
    INSTANCE_FN(GetPhysicalDeviceDisplayProperties2KHR)
    INSTANCE_FN(GetDisplayModePropertiesKHR)
    INSTANCE_FN(GetDisplayModeProperties2KHR)
    INSTANCE_FN(GetDisplayPlaneCapabilitiesKHR)
    INSTANCE_FN(GetDisplayPlaneCapabilities2KHR)
    INSTANCE_FN(CreateDisplayPlaneSurfaceKHR)
    INSTANCE_FN(DestroySurfaceKHR)
    INSTANCE_FN(GetPhysicalDeviceSurfaceCapabilitiesKHR)
    INSTANCE_FN(GetPhysicalDeviceSurfaceCapabilities2KHR)
    INSTANCE_FN(GetPhysicalDeviceMemoryProperties)
#undef INSTANCE_FN

    if (!store((void **) instances, inst)) free(inst);
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL rot_DestroyInstance(VkInstance instance, const VkAllocationCallbacks *allocator) {
    rot_instance *inst = find_instance(instance);
    if (!inst) return;
    PFN_vkDestroyInstance destroy = inst->DestroyInstance;
    forget((void **) instances, inst);
    free(inst);
    destroy(instance, allocator);
}

static int turned_sideways(rot_instance *inst) {
    return inst && (inst->turns & 1);
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetPhysicalDeviceDisplayPropertiesKHR(VkPhysicalDevice physical,
                                                                               uint32_t *count,
                                                                               VkDisplayPropertiesKHR *properties) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetPhysicalDeviceDisplayPropertiesKHR(physical, count, properties);
    if (properties && turned_sideways(inst)) {
        for (uint32_t i = 0; i < *count; i++) {
            swap_extent(&properties[i].physicalDimensions);
            swap_extent(&properties[i].physicalResolution);
        }
    }
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetPhysicalDeviceDisplayProperties2KHR(VkPhysicalDevice physical,
                                                                                uint32_t *count,
                                                                                VkDisplayProperties2KHR *properties) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetPhysicalDeviceDisplayProperties2KHR(physical, count, properties);
    if (properties && turned_sideways(inst)) {
        for (uint32_t i = 0; i < *count; i++) {
            swap_extent(&properties[i].displayProperties.physicalDimensions);
            swap_extent(&properties[i].displayProperties.physicalResolution);
        }
    }
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetDisplayModePropertiesKHR(VkPhysicalDevice physical, VkDisplayKHR display,
                                                                     uint32_t *count,
                                                                     VkDisplayModePropertiesKHR *properties) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetDisplayModePropertiesKHR(physical, display, count, properties);
    if (properties && turned_sideways(inst)) {
        for (uint32_t i = 0; i < *count; i++) swap_extent(&properties[i].parameters.visibleRegion);
    }
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetDisplayModeProperties2KHR(VkPhysicalDevice physical, VkDisplayKHR display,
                                                                      uint32_t *count,
                                                                      VkDisplayModeProperties2KHR *properties) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetDisplayModeProperties2KHR(physical, display, count, properties);
    if (properties && turned_sideways(inst)) {
        for (uint32_t i = 0; i < *count; i++) {
            swap_extent(&properties[i].displayModeProperties.parameters.visibleRegion);
        }
    }
    return result;
}

static void swap_plane_capabilities(VkDisplayPlaneCapabilitiesKHR *caps) {
    swap_extent(&caps->minSrcExtent);
    swap_extent(&caps->maxSrcExtent);
    swap_extent(&caps->minDstExtent);
    swap_extent(&caps->maxDstExtent);
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetDisplayPlaneCapabilitiesKHR(VkPhysicalDevice physical,
                                                                        VkDisplayModeKHR mode, uint32_t plane,
                                                                        VkDisplayPlaneCapabilitiesKHR *caps) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetDisplayPlaneCapabilitiesKHR(physical, mode, plane, caps);
    if (result == VK_SUCCESS && turned_sideways(inst)) swap_plane_capabilities(caps);
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetDisplayPlaneCapabilities2KHR(VkPhysicalDevice physical,
                                                                         const VkDisplayPlaneInfo2KHR *info,
                                                                         VkDisplayPlaneCapabilities2KHR *caps) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetDisplayPlaneCapabilities2KHR(physical, info, caps);
    if (result == VK_SUCCESS && turned_sideways(inst)) swap_plane_capabilities(&caps->capabilities);
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_CreateDisplayPlaneSurfaceKHR(VkInstance instance,
                                                                      const VkDisplaySurfaceCreateInfoKHR *info,
                                                                      const VkAllocationCallbacks *allocator,
                                                                      VkSurfaceKHR *surface) {
    rot_instance *inst = find_instance(instance);
    if (!inst->turns) return inst->CreateDisplayPlaneSurfaceKHR(instance, info, allocator, surface);

    VkDisplaySurfaceCreateInfoKHR real = *info;
    if (inst->turns & 1) swap_extent(&real.imageExtent);

    VkResult result = inst->CreateDisplayPlaneSurfaceKHR(instance, &real, allocator, surface);
    if (result == VK_SUCCESS) {
        pthread_mutex_lock(&lock);
        for (int i = 0; i < MAX_OBJECTS; i++) {
            if (inst->surfaces[i] == VK_NULL_HANDLE) {
                inst->surfaces[i] = *surface;
                break;
            }
        }
        pthread_mutex_unlock(&lock);
    }
    return result;
}

static VKAPI_ATTR void VKAPI_CALL rot_DestroySurfaceKHR(VkInstance instance, VkSurfaceKHR surface,
                                                       const VkAllocationCallbacks *allocator) {
    rot_instance *inst = find_instance(instance);
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_OBJECTS; i++) {
        if (surface != VK_NULL_HANDLE && inst->surfaces[i] == surface) inst->surfaces[i] = VK_NULL_HANDLE;
    }
    pthread_mutex_unlock(&lock);
    inst->DestroySurfaceKHR(instance, surface, allocator);
}

static void swap_surface_capabilities(VkSurfaceCapabilitiesKHR *caps) {
    if (caps->currentExtent.width != 0xFFFFFFFFu) swap_extent(&caps->currentExtent);
    swap_extent(&caps->minImageExtent);
    swap_extent(&caps->maxImageExtent);
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetPhysicalDeviceSurfaceCapabilitiesKHR(VkPhysicalDevice physical,
                                                                                 VkSurfaceKHR surface,
                                                                                 VkSurfaceCapabilitiesKHR *caps) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetPhysicalDeviceSurfaceCapabilitiesKHR(physical, surface, caps);
    if (result == VK_SUCCESS && turned_sideways(inst) && surface_turned(inst, surface)) swap_surface_capabilities(caps);
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetPhysicalDeviceSurfaceCapabilities2KHR(
    VkPhysicalDevice physical, const VkPhysicalDeviceSurfaceInfo2KHR *info, VkSurfaceCapabilities2KHR *caps) {
    rot_instance *inst = find_instance(physical);
    VkResult result = inst->GetPhysicalDeviceSurfaceCapabilities2KHR(physical, info, caps);
    if (result == VK_SUCCESS && turned_sideways(inst) && surface_turned(inst, info->surface)) {
        swap_surface_capabilities(&caps->surfaceCapabilities);
    }
    return result;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_CreateDevice(VkPhysicalDevice physical, const VkDeviceCreateInfo *info,
                                                       const VkAllocationCallbacks *allocator, VkDevice *device) {
    VkLayerDeviceCreateInfo *link = (VkLayerDeviceCreateInfo *) info->pNext;
    while (link && !(link->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO && link->function == VK_LAYER_LINK_INFO)) {
        link = (VkLayerDeviceCreateInfo *) link->pNext;
    }
    if (!link) return VK_ERROR_INITIALIZATION_FAILED;

    PFN_vkGetInstanceProcAddr gipa = link->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    PFN_vkGetDeviceProcAddr gdpa = link->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;

    rot_instance *inst = find_instance(physical);
    PFN_vkCreateDevice create = (PFN_vkCreateDevice) gipa(inst->instance, "vkCreateDevice");
    VkResult result = create(physical, info, allocator, device);
    if (result != VK_SUCCESS) return result;

    rot_device *dev = calloc(1, sizeof(*dev));
    if (!dev) return VK_SUCCESS;

    VkLayerDeviceCreateInfo *loader = (VkLayerDeviceCreateInfo *) info->pNext;
    while (loader && !(loader->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO &&
                       loader->function == VK_LOADER_DATA_CALLBACK)) {
        loader = (VkLayerDeviceCreateInfo *) loader->pNext;
    }

    dev->key = dispatch_key(*device);
    dev->device = *device;
    dev->physical = physical;
    dev->inst = inst;
    dev->gdpa = gdpa;
    dev->set_loader_data = loader ? loader->u.pfnSetDeviceLoaderData : NULL;
#define DEVICE_FN(name) dev->name = (PFN_vk##name) gdpa(*device, "vk" #name);
    DEVICE_FUNCTIONS
#undef DEVICE_FN

    if (!store((void **) devices, dev)) free(dev);
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL rot_DestroyDevice(VkDevice device, const VkAllocationCallbacks *allocator) {
    rot_device *dev = find_device(device);
    if (!dev) return;
    PFN_vkDestroyDevice destroy = dev->DestroyDevice;
    forget((void **) devices, dev);
    free(dev);
    destroy(device, allocator);
}

static void remember_queue(rot_device *dev, VkQueue queue, uint32_t family) {
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_QUEUES; i++) {
        if (dev->queues[i] == queue) break;
        if (dev->queues[i] == VK_NULL_HANDLE) {
            dev->queues[i] = queue;
            dev->queue_families[i] = family;
            break;
        }
    }
    pthread_mutex_unlock(&lock);
}

static uint32_t queue_family(rot_device *dev, VkQueue queue) {
    uint32_t family = 0;
    pthread_mutex_lock(&lock);
    for (int i = 0; i < MAX_QUEUES; i++) {
        if (dev->queues[i] == queue) family = dev->queue_families[i];
    }
    pthread_mutex_unlock(&lock);
    return family;
}

static VKAPI_ATTR void VKAPI_CALL rot_GetDeviceQueue(VkDevice device, uint32_t family, uint32_t index, VkQueue *queue) {
    rot_device *dev = find_device(device);
    dev->GetDeviceQueue(device, family, index, queue);
    if (*queue) remember_queue(dev, *queue, family);
}

static VKAPI_ATTR void VKAPI_CALL rot_GetDeviceQueue2(VkDevice device, const VkDeviceQueueInfo2 *info, VkQueue *queue) {
    rot_device *dev = find_device(device);
    dev->GetDeviceQueue2(device, info, queue);
    if (*queue) remember_queue(dev, *queue, info->queueFamilyIndex);
}

static uint32_t memory_type(rot_device *dev, uint32_t bits) {
    VkPhysicalDeviceMemoryProperties props;
    dev->inst->GetPhysicalDeviceMemoryProperties(dev->physical, &props);
    for (uint32_t i = 0; i < props.memoryTypeCount; i++) {
        if ((bits & (1u << i)) && (props.memoryTypes[i].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)) return i;
    }
    for (uint32_t i = 0; i < props.memoryTypeCount; i++) {
        if (bits & (1u << i)) return i;
    }
    return 0;
}

static void destroy_swapchain_resources(rot_swapchain *sc) {
    rot_device *dev = sc->dev;
    VkDevice device = dev->device;

    for (uint32_t i = 0; i < sc->count; i++) {
        if (sc->fences[i]) dev->DestroyFence(device, sc->fences[i], NULL);
        if (sc->done[i]) dev->DestroySemaphore(device, sc->done[i], NULL);
        if (sc->framebuffers[i]) dev->DestroyFramebuffer(device, sc->framebuffers[i], NULL);
        if (sc->real_views[i]) dev->DestroyImageView(device, sc->real_views[i], NULL);
        if (sc->app_views[i]) dev->DestroyImageView(device, sc->app_views[i], NULL);
        if (sc->app_images[i]) dev->DestroyImage(device, sc->app_images[i], NULL);
        if (sc->app_memory[i]) dev->FreeMemory(device, sc->app_memory[i], NULL);
    }
    if (sc->command_pool) dev->DestroyCommandPool(device, sc->command_pool, NULL);
    if (sc->pipeline) dev->DestroyPipeline(device, sc->pipeline, NULL);
    if (sc->layout) dev->DestroyPipelineLayout(device, sc->layout, NULL);
    if (sc->pool) dev->DestroyDescriptorPool(device, sc->pool, NULL);
    if (sc->set_layout) dev->DestroyDescriptorSetLayout(device, sc->set_layout, NULL);
    if (sc->sampler) dev->DestroySampler(device, sc->sampler, NULL);
    if (sc->render_pass) dev->DestroyRenderPass(device, sc->render_pass, NULL);
}

static VkResult create_pipeline(rot_swapchain *sc, VkExtent2D real_extent) {
    rot_device *dev = sc->dev;
    VkDevice device = dev->device;
    VkResult result;

    VkAttachmentDescription attachment = {
        .format = sc->format,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .loadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
        .storeOp = VK_ATTACHMENT_STORE_OP_STORE,
        .stencilLoadOp = VK_ATTACHMENT_LOAD_OP_DONT_CARE,
        .stencilStoreOp = VK_ATTACHMENT_STORE_OP_DONT_CARE,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        .finalLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
    };
    VkAttachmentReference reference = {0, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL};
    VkSubpassDescription subpass = {
        .pipelineBindPoint = VK_PIPELINE_BIND_POINT_GRAPHICS,
        .colorAttachmentCount = 1,
        .pColorAttachments = &reference,
    };
    VkSubpassDependency dependency = {
        .srcSubpass = VK_SUBPASS_EXTERNAL,
        .dstSubpass = 0,
        .srcStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
        .dstStageMask = VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
        .dstAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
    };
    VkRenderPassCreateInfo pass_info = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_CREATE_INFO,
        .attachmentCount = 1,
        .pAttachments = &attachment,
        .subpassCount = 1,
        .pSubpasses = &subpass,
        .dependencyCount = 1,
        .pDependencies = &dependency,
    };
    result = dev->CreateRenderPass(device, &pass_info, NULL, &sc->render_pass);
    if (result != VK_SUCCESS) return result;

    VkSamplerCreateInfo sampler_info = {
        .sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .magFilter = VK_FILTER_NEAREST,
        .minFilter = VK_FILTER_NEAREST,
        .mipmapMode = VK_SAMPLER_MIPMAP_MODE_NEAREST,
        .addressModeU = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeV = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .maxLod = 0.0f,
    };
    result = dev->CreateSampler(device, &sampler_info, NULL, &sc->sampler);
    if (result != VK_SUCCESS) return result;

    VkDescriptorSetLayoutBinding binding = {
        .binding = 0,
        .descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
        .descriptorCount = 1,
        .stageFlags = VK_SHADER_STAGE_FRAGMENT_BIT,
    };
    VkDescriptorSetLayoutCreateInfo set_layout_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO,
        .bindingCount = 1,
        .pBindings = &binding,
    };
    result = dev->CreateDescriptorSetLayout(device, &set_layout_info, NULL, &sc->set_layout);
    if (result != VK_SUCCESS) return result;

    VkDescriptorPoolSize pool_size = {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, sc->count};
    VkDescriptorPoolCreateInfo pool_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
        .maxSets = sc->count,
        .poolSizeCount = 1,
        .pPoolSizes = &pool_size,
    };
    result = dev->CreateDescriptorPool(device, &pool_info, NULL, &sc->pool);
    if (result != VK_SUCCESS) return result;

    VkPushConstantRange push = {VK_SHADER_STAGE_VERTEX_BIT, 0, sizeof(int32_t)};
    VkPipelineLayoutCreateInfo layout_info = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO,
        .setLayoutCount = 1,
        .pSetLayouts = &sc->set_layout,
        .pushConstantRangeCount = 1,
        .pPushConstantRanges = &push,
    };
    result = dev->CreatePipelineLayout(device, &layout_info, NULL, &sc->layout);
    if (result != VK_SUCCESS) return result;

    VkShaderModule vertex = VK_NULL_HANDLE, fragment = VK_NULL_HANDLE;
    VkShaderModuleCreateInfo vertex_info = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize = sizeof(rotate_vert_spv),
        .pCode = rotate_vert_spv,
    };
    VkShaderModuleCreateInfo fragment_info = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
        .codeSize = sizeof(rotate_frag_spv),
        .pCode = rotate_frag_spv,
    };
    result = dev->CreateShaderModule(device, &vertex_info, NULL, &vertex);
    if (result == VK_SUCCESS) result = dev->CreateShaderModule(device, &fragment_info, NULL, &fragment);

    if (result == VK_SUCCESS) {
        VkPipelineShaderStageCreateInfo stages[2] = {
            {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
             .stage = VK_SHADER_STAGE_VERTEX_BIT,
             .module = vertex,
             .pName = "main"},
            {.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
             .stage = VK_SHADER_STAGE_FRAGMENT_BIT,
             .module = fragment,
             .pName = "main"},
        };
        VkPipelineVertexInputStateCreateInfo vertex_input = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO,
        };
        VkPipelineInputAssemblyStateCreateInfo assembly = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO,
            .topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST,
        };
        VkViewport viewport = {0.0f, 0.0f, (float) real_extent.width, (float) real_extent.height, 0.0f, 1.0f};
        VkRect2D scissor = {{0, 0}, real_extent};
        VkPipelineViewportStateCreateInfo viewport_state = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO,
            .viewportCount = 1,
            .pViewports = &viewport,
            .scissorCount = 1,
            .pScissors = &scissor,
        };
        VkPipelineRasterizationStateCreateInfo raster = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO,
            .polygonMode = VK_POLYGON_MODE_FILL,
            .cullMode = VK_CULL_MODE_NONE,
            .frontFace = VK_FRONT_FACE_COUNTER_CLOCKWISE,
            .lineWidth = 1.0f,
        };
        VkPipelineMultisampleStateCreateInfo multisample = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO,
            .rasterizationSamples = VK_SAMPLE_COUNT_1_BIT,
        };
        VkPipelineColorBlendAttachmentState blend_attachment = {
            .colorWriteMask = VK_COLOR_COMPONENT_R_BIT | VK_COLOR_COMPONENT_G_BIT | VK_COLOR_COMPONENT_B_BIT |
                              VK_COLOR_COMPONENT_A_BIT,
        };
        VkPipelineColorBlendStateCreateInfo blend = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO,
            .attachmentCount = 1,
            .pAttachments = &blend_attachment,
        };
        VkGraphicsPipelineCreateInfo pipeline_info = {
            .sType = VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO,
            .stageCount = 2,
            .pStages = stages,
            .pVertexInputState = &vertex_input,
            .pInputAssemblyState = &assembly,
            .pViewportState = &viewport_state,
            .pRasterizationState = &raster,
            .pMultisampleState = &multisample,
            .pColorBlendState = &blend,
            .layout = sc->layout,
            .renderPass = sc->render_pass,
        };
        result = dev->CreateGraphicsPipelines(device, VK_NULL_HANDLE, 1, &pipeline_info, NULL, &sc->pipeline);
    }

    if (vertex) dev->DestroyShaderModule(device, vertex, NULL);
    if (fragment) dev->DestroyShaderModule(device, fragment, NULL);
    return result;
}

static VkResult create_images(rot_swapchain *sc, const VkSwapchainCreateInfoKHR *info, VkExtent2D real_extent) {
    rot_device *dev = sc->dev;
    VkDevice device = dev->device;
    VkResult result;

    const VkImageFormatListCreateInfo *format_list = NULL;
    for (const VkBaseInStructure *next = info->pNext; next; next = next->pNext) {
        if (next->sType == VK_STRUCTURE_TYPE_IMAGE_FORMAT_LIST_CREATE_INFO) {
            format_list = (const VkImageFormatListCreateInfo *) next;
        }
    }

    VkDescriptorSetLayout layouts[MAX_IMAGES];
    for (uint32_t i = 0; i < sc->count; i++) layouts[i] = sc->set_layout;
    VkDescriptorSetAllocateInfo set_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
        .descriptorPool = sc->pool,
        .descriptorSetCount = sc->count,
        .pSetLayouts = layouts,
    };
    result = dev->AllocateDescriptorSets(device, &set_info, sc->sets);
    if (result != VK_SUCCESS) return result;

    for (uint32_t i = 0; i < sc->count; i++) {
        VkImageFormatListCreateInfo list_copy;
        VkImageCreateInfo image_info = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
            .imageType = VK_IMAGE_TYPE_2D,
            .format = info->imageFormat,
            .extent = {info->imageExtent.width, info->imageExtent.height, 1},
            .mipLevels = 1,
            .arrayLayers = info->imageArrayLayers,
            .samples = VK_SAMPLE_COUNT_1_BIT,
            .tiling = VK_IMAGE_TILING_OPTIMAL,
            .usage = info->imageUsage | VK_IMAGE_USAGE_SAMPLED_BIT,
            .sharingMode = info->imageSharingMode,
            .queueFamilyIndexCount = info->queueFamilyIndexCount,
            .pQueueFamilyIndices = info->pQueueFamilyIndices,
            .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        };
        if (info->flags & VK_SWAPCHAIN_CREATE_MUTABLE_FORMAT_BIT_KHR) {
            image_info.flags |= VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT;
            if (format_list) {
                list_copy = *format_list;
                list_copy.pNext = NULL;
                image_info.pNext = &list_copy;
            }
        }
        result = dev->CreateImage(device, &image_info, NULL, &sc->app_images[i]);
        if (result != VK_SUCCESS) return result;

        VkMemoryRequirements requirements;
        dev->GetImageMemoryRequirements(device, sc->app_images[i], &requirements);
        VkMemoryAllocateInfo alloc_info = {
            .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
            .allocationSize = requirements.size,
            .memoryTypeIndex = memory_type(dev, requirements.memoryTypeBits),
        };
        result = dev->AllocateMemory(device, &alloc_info, NULL, &sc->app_memory[i]);
        if (result != VK_SUCCESS) return result;
        result = dev->BindImageMemory(device, sc->app_images[i], sc->app_memory[i], 0);
        if (result != VK_SUCCESS) return result;

        VkImageViewCreateInfo view_info = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
            .image = sc->app_images[i],
            .viewType = VK_IMAGE_VIEW_TYPE_2D,
            .format = info->imageFormat,
            .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
        };
        result = dev->CreateImageView(device, &view_info, NULL, &sc->app_views[i]);
        if (result != VK_SUCCESS) return result;

        view_info.image = sc->real_images[i];
        result = dev->CreateImageView(device, &view_info, NULL, &sc->real_views[i]);
        if (result != VK_SUCCESS) return result;

        VkFramebufferCreateInfo framebuffer_info = {
            .sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,
            .renderPass = sc->render_pass,
            .attachmentCount = 1,
            .pAttachments = &sc->real_views[i],
            .width = real_extent.width,
            .height = real_extent.height,
            .layers = 1,
        };
        result = dev->CreateFramebuffer(device, &framebuffer_info, NULL, &sc->framebuffers[i]);
        if (result != VK_SUCCESS) return result;

        VkDescriptorImageInfo image_desc = {sc->sampler, sc->app_views[i], VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
        VkWriteDescriptorSet write = {
            .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
            .dstSet = sc->sets[i],
            .dstBinding = 0,
            .descriptorCount = 1,
            .descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,
            .pImageInfo = &image_desc,
        };
        dev->UpdateDescriptorSets(device, 1, &write, 0, NULL);

        VkSemaphoreCreateInfo semaphore_info = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        result = dev->CreateSemaphore(device, &semaphore_info, NULL, &sc->done[i]);
        if (result != VK_SUCCESS) return result;

        VkFenceCreateInfo fence_info = {
            .sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO,
            .flags = VK_FENCE_CREATE_SIGNALED_BIT,
        };
        result = dev->CreateFence(device, &fence_info, NULL, &sc->fences[i]);
        if (result != VK_SUCCESS) return result;
    }
    return VK_SUCCESS;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_CreateSwapchainKHR(VkDevice device, const VkSwapchainCreateInfoKHR *info,
                                                            const VkAllocationCallbacks *allocator,
                                                            VkSwapchainKHR *swapchain) {
    rot_device *dev = find_device(device);
    rot_instance *inst = dev->inst;
    if (!inst->turns || !surface_turned(inst, info->surface)) {
        return dev->CreateSwapchainKHR(device, info, allocator, swapchain);
    }

    VkSwapchainCreateInfoKHR real = *info;
    if (inst->turns & 1) swap_extent(&real.imageExtent);
    real.imageUsage |= VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    real.preTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR;

    VkResult result = dev->CreateSwapchainKHR(device, &real, allocator, swapchain);
    if (result != VK_SUCCESS) return result;

    rot_swapchain *sc = calloc(1, sizeof(*sc));
    if (!sc) return VK_ERROR_OUT_OF_HOST_MEMORY;
    sc->swapchain = *swapchain;
    sc->dev = dev;
    sc->extent = info->imageExtent;
    sc->format = info->imageFormat;

    uint32_t count = 0;
    dev->GetSwapchainImagesKHR(device, *swapchain, &count, NULL);
    if (count > MAX_IMAGES) count = MAX_IMAGES;
    dev->GetSwapchainImagesKHR(device, *swapchain, &count, sc->real_images);
    sc->count = count;

    result = create_pipeline(sc, real.imageExtent);
    if (result == VK_SUCCESS) result = create_images(sc, info, real.imageExtent);
    if (result != VK_SUCCESS || !store((void **) swapchains, sc)) {
        destroy_swapchain_resources(sc);
        dev->DestroySwapchainKHR(device, *swapchain, allocator);
        free(sc);
        *swapchain = VK_NULL_HANDLE;
        return result != VK_SUCCESS ? result : VK_ERROR_OUT_OF_HOST_MEMORY;
    }
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL rot_DestroySwapchainKHR(VkDevice device, VkSwapchainKHR swapchain,
                                                         const VkAllocationCallbacks *allocator) {
    rot_device *dev = find_device(device);
    rot_swapchain *sc = find_swapchain(swapchain);
    if (sc) {
        dev->DeviceWaitIdle(device);
        forget((void **) swapchains, sc);
        destroy_swapchain_resources(sc);
        free(sc);
    }
    dev->DestroySwapchainKHR(device, swapchain, allocator);
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_GetSwapchainImagesKHR(VkDevice device, VkSwapchainKHR swapchain,
                                                               uint32_t *count, VkImage *images) {
    rot_device *dev = find_device(device);
    rot_swapchain *sc = find_swapchain(swapchain);
    if (!sc) return dev->GetSwapchainImagesKHR(device, swapchain, count, images);

    if (!images) {
        *count = sc->count;
        return VK_SUCCESS;
    }
    uint32_t n = *count < sc->count ? *count : sc->count;
    memcpy(images, sc->app_images, n * sizeof(VkImage));
    *count = n;
    return n < sc->count ? VK_INCOMPLETE : VK_SUCCESS;
}

static VkResult record_commands(rot_swapchain *sc, uint32_t family) {
    rot_device *dev = sc->dev;
    VkDevice device = dev->device;
    VkResult result;

    VkCommandPoolCreateInfo pool_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
        .queueFamilyIndex = family,
    };
    result = dev->CreateCommandPool(device, &pool_info, NULL, &sc->command_pool);
    if (result != VK_SUCCESS) return result;

    VkCommandBufferAllocateInfo alloc_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = sc->command_pool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = sc->count,
    };
    result = dev->AllocateCommandBuffers(device, &alloc_info, sc->commands);
    if (result != VK_SUCCESS) return result;

    const int32_t turns = dev->inst->turns;
    VkExtent2D real_extent = sc->extent;
    if (turns & 1) swap_extent(&real_extent);

    for (uint32_t i = 0; i < sc->count; i++) {
        VkCommandBuffer cmd = sc->commands[i];
        if (dev->set_loader_data) dev->set_loader_data(device, cmd);

        VkCommandBufferBeginInfo begin = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        dev->BeginCommandBuffer(cmd, &begin);

        VkImageMemoryBarrier to_read = {
            .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            .srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT,
            .dstAccessMask = VK_ACCESS_SHADER_READ_BIT,
            .oldLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
            .newLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .image = sc->app_images[i],
            .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1},
        };
        dev->CmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, 0, 0,
                                NULL, 0, NULL, 1, &to_read);

        VkRenderPassBeginInfo pass = {
            .sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
            .renderPass = sc->render_pass,
            .framebuffer = sc->framebuffers[i],
            .renderArea = {{0, 0}, real_extent},
        };
        dev->CmdBeginRenderPass(cmd, &pass, VK_SUBPASS_CONTENTS_INLINE);
        dev->CmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, sc->pipeline);
        dev->CmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, sc->layout, 0, 1, &sc->sets[i], 0, NULL);
        dev->CmdPushConstants(cmd, sc->layout, VK_SHADER_STAGE_VERTEX_BIT, 0, sizeof(turns), &turns);
        dev->CmdDraw(cmd, 3, 1, 0, 0);
        dev->CmdEndRenderPass(cmd);

        VkImageMemoryBarrier to_present = to_read;
        to_present.srcAccessMask = VK_ACCESS_SHADER_READ_BIT;
        to_present.dstAccessMask = 0;
        to_present.oldLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        to_present.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
        dev->CmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0,
                                NULL, 0, NULL, 1, &to_present);

        result = dev->EndCommandBuffer(cmd);
        if (result != VK_SUCCESS) return result;
    }

    sc->command_family = family;
    sc->recorded = 1;
    return VK_SUCCESS;
}

static VKAPI_ATTR VkResult VKAPI_CALL rot_QueuePresentKHR(VkQueue queue, const VkPresentInfoKHR *info) {
    rot_device *dev = find_device(queue);
    uint32_t turned = 0;
    for (uint32_t s = 0; s < info->swapchainCount; s++) {
        if (find_swapchain(info->pSwapchains[s])) turned++;
    }
    if (!turned) return dev->QueuePresentKHR(queue, info);

    VkSemaphore waits[MAX_OBJECTS];
    uint32_t wait_count = 0;
    int app_waits_used = 0;

    for (uint32_t s = 0; s < info->swapchainCount; s++) {
        rot_swapchain *sc = find_swapchain(info->pSwapchains[s]);
        if (!sc) continue;

        const uint32_t index = info->pImageIndices[s];
        if (index >= sc->count) return VK_ERROR_OUT_OF_DATE_KHR;

        if (!sc->recorded) {
            VkResult result = record_commands(sc, queue_family(dev, queue));
            if (result != VK_SUCCESS) return result;
        }

        dev->WaitForFences(dev->device, 1, &sc->fences[index], VK_TRUE, UINT64_MAX);
        dev->ResetFences(dev->device, 1, &sc->fences[index]);

        VkPipelineStageFlags stages[MAX_OBJECTS];
        for (uint32_t w = 0; w < info->waitSemaphoreCount && w < MAX_OBJECTS; w++) {
            stages[w] = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        }

        VkSubmitInfo submit = {
            .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
            .waitSemaphoreCount = app_waits_used ? 0 : info->waitSemaphoreCount,
            .pWaitSemaphores = info->pWaitSemaphores,
            .pWaitDstStageMask = stages,
            .commandBufferCount = 1,
            .pCommandBuffers = &sc->commands[index],
            .signalSemaphoreCount = 1,
            .pSignalSemaphores = &sc->done[index],
        };
        VkResult result = dev->QueueSubmit(queue, 1, &submit, sc->fences[index]);
        if (result != VK_SUCCESS) return result;

        app_waits_used = 1;
        if (wait_count < MAX_OBJECTS) waits[wait_count++] = sc->done[index];
    }

    VkPresentInfoKHR present = *info;
    present.waitSemaphoreCount = wait_count;
    present.pWaitSemaphores = waits;
    return dev->QueuePresentKHR(queue, &present);
}

static PFN_vkVoidFunction intercepted(const char *name) {
#define INTERCEPT(fn)                                                                                                  \
    if (!strcmp(name, "vk" #fn)) return (PFN_vkVoidFunction) rot_##fn;
    INTERCEPT(CreateInstance)
    INTERCEPT(DestroyInstance)
    INTERCEPT(CreateDevice)
    INTERCEPT(DestroyDevice)
    INTERCEPT(GetPhysicalDeviceDisplayPropertiesKHR)
    INTERCEPT(GetPhysicalDeviceDisplayProperties2KHR)
    INTERCEPT(GetDisplayModePropertiesKHR)
    INTERCEPT(GetDisplayModeProperties2KHR)
    INTERCEPT(GetDisplayPlaneCapabilitiesKHR)
    INTERCEPT(GetDisplayPlaneCapabilities2KHR)
    INTERCEPT(CreateDisplayPlaneSurfaceKHR)
    INTERCEPT(DestroySurfaceKHR)
    INTERCEPT(GetPhysicalDeviceSurfaceCapabilitiesKHR)
    INTERCEPT(GetPhysicalDeviceSurfaceCapabilities2KHR)
    INTERCEPT(GetDeviceQueue)
    INTERCEPT(GetDeviceQueue2)
    INTERCEPT(CreateSwapchainKHR)
    INTERCEPT(DestroySwapchainKHR)
    INTERCEPT(GetSwapchainImagesKHR)
    INTERCEPT(QueuePresentKHR)
#undef INTERCEPT
    return NULL;
}

static int device_level(const char *name) {
    return !strcmp(name, "vkDestroyDevice") || !strcmp(name, "vkGetDeviceQueue") ||
           !strcmp(name, "vkGetDeviceQueue2") || !strcmp(name, "vkCreateSwapchainKHR") ||
           !strcmp(name, "vkDestroySwapchainKHR") || !strcmp(name, "vkGetSwapchainImagesKHR") ||
           !strcmp(name, "vkQueuePresentKHR");
}

EXPORT VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL muos_rotate_GetDeviceProcAddr(VkDevice device, const char *name);

EXPORT VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL muos_rotate_GetInstanceProcAddr(VkInstance instance,
                                                                               const char *name) {
    if (!strcmp(name, "vkGetInstanceProcAddr")) return (PFN_vkVoidFunction) muos_rotate_GetInstanceProcAddr;
    if (!strcmp(name, "vkGetDeviceProcAddr")) return (PFN_vkVoidFunction) muos_rotate_GetDeviceProcAddr;

    PFN_vkVoidFunction ours = intercepted(name);
    if (ours) return ours;

    if (!instance) return NULL;
    rot_instance *inst = find_instance(instance);
    return inst ? inst->gipa(instance, name) : NULL;
}

EXPORT VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL muos_rotate_GetDeviceProcAddr(VkDevice device, const char *name) {
    if (!strcmp(name, "vkGetDeviceProcAddr")) return (PFN_vkVoidFunction) muos_rotate_GetDeviceProcAddr;
    if (device_level(name)) return intercepted(name);

    rot_device *dev = find_device(device);
    return dev ? dev->gdpa(device, name) : NULL;
}
