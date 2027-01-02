// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Test-only independent reference. Run only with locally verified shader fixtures.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>
#include <windows.h>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
using Bytes = std::vector<uint8_t>;

static void check(HRESULT hr, int line) {
    if (FAILED(hr)) {
        fprintf(stderr, "Direct3D call at line %d failed (0x%08lx)\n", line, hr);
        exit(2);
    }
}
#define CHECK(call) check((call), __LINE__)
constexpr UINT size = 32, pitch = size * 16, texBytes = pitch * size;
constexpr UINT cbSize = 65536;
constexpr auto format = DXGI_FORMAT_R32G32B32A32_FLOAT;
static Bytes readFile(const char* path) {
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    if (!f || f.tellg() < 1 || f.tellg() > 8 * 1024 * 1024)
        throw std::runtime_error("Invalid test input");
    Bytes data(static_cast<size_t>(f.tellg()));
    if (!f.seekg(0).read((char*)data.data(), data.size()))
        throw std::runtime_error("Incomplete test input");
    return data;
}

int main(int argc, char** argv) try {
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> warp;
    CHECK(CreateDXGIFactory2(0, IID_PPV_ARGS(&factory)));
    CHECK(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp)));
    ComPtr<ID3D12Device> device;
    CHECK(D3D12CreateDevice(warp.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_FEATURE_DATA_SHADER_MODEL shaderModel{D3D_SHADER_MODEL_6_6};
    CHECK(device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL, &shaderModel, sizeof(shaderModel)));
    printf("WARP SM %x\n", shaderModel.HighestShaderModel);
    if (argc == 1)
        return 0;
    if (argc != 6)
        throw std::runtime_error("Expected vertex, pixel, inputs, binding profile and output");
    auto vs = readFile(argv[1]), ps = readFile(argv[2]), data = readFile(argv[3]);
    const UINT profile = atoi(argv[4]);
    const bool hair = profile == 2;
    const bool eye = profile == 3;
    const UINT volume = profile == 1 ? 1 : 0;
    const UINT cbCount = hair ? 6 : 5, srvCount = hair ? 36 : eye ? 20 : 19;
    if (profile > 3 || data.size() != cbCount * cbSize + srvCount * texBytes)
        throw std::runtime_error("Invalid inputs");
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    ComPtr<ID3D12CommandQueue> queue;
    CHECK(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue)));
    ComPtr<ID3D12CommandAllocator> alloc;
    CHECK(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&alloc)));
    ComPtr<ID3D12GraphicsCommandList> cmd;
    CHECK(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, alloc.Get(), nullptr,
                                    IID_PPV_ARGS(&cmd)));

    D3D12_DESCRIPTOR_RANGE ranges[] = {{D3D12_DESCRIPTOR_RANGE_TYPE_CBV, cbCount, 0, 0, 0},
                                       {D3D12_DESCRIPTOR_RANGE_TYPE_SRV, srvCount, 0, 0, cbCount}};
    D3D12_ROOT_PARAMETER root{};
    root.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    root.DescriptorTable = {2, ranges};
    root.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    D3D12_STATIC_SAMPLER_DESC samplers[11]{};
    for (UINT i = 0; i < 11; ++i) {
        auto& s = samplers[i];
        s.Filter = D3D12_FILTER_MIN_MAG_MIP_POINT;
        s.AddressU = s.AddressV = s.AddressW =
            eye ? D3D12_TEXTURE_ADDRESS_MODE_WRAP : D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        s.MaxAnisotropy = 1;
        s.ComparisonFunc = D3D12_COMPARISON_FUNC_ALWAYS;
        s.ShaderRegister = i;
        s.ShaderVisibility = D3D12_SHADER_VISIBILITY_PIXEL;
    }
    D3D12_ROOT_SIGNATURE_DESC rootDesc{1, &root, 11, samplers, D3D12_ROOT_SIGNATURE_FLAG_NONE};
    ComPtr<ID3DBlob> blob, errors;
    CHECK(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, &errors));
    ComPtr<ID3D12RootSignature> signature;
    CHECK(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(),
                                      IID_PPV_ARGS(&signature)));
    D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
    p.pRootSignature = signature.Get();
    p.VS = {vs.data(), vs.size()};
    p.PS = {ps.data(), ps.size()};
    p.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    p.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    p.RasterizerState.DepthClipEnable = TRUE;
    p.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    p.SampleMask = UINT_MAX;
    p.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    p.NumRenderTargets = 7;
    for (UINT i = 0; i < 7; ++i)
        p.RTVFormats[i] = format;
    p.SampleDesc.Count = 1;
    ComPtr<ID3D12PipelineState> pipeline;
    CHECK(device->CreateGraphicsPipelineState(&p, IID_PPV_ARGS(&pipeline)));

    auto makeHeap = [&](D3D12_DESCRIPTOR_HEAP_TYPE type, UINT count, D3D12_DESCRIPTOR_HEAP_FLAGS flags) {
        D3D12_DESCRIPTOR_HEAP_DESC desc{type, count, flags, 0};
        ComPtr<ID3D12DescriptorHeap> heap;
        CHECK(device->CreateDescriptorHeap(&desc, IID_PPV_ARGS(&heap)));
        return heap;
    };
    auto heap = makeHeap(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, cbCount + srvCount,
                         D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE);
    auto rtv = makeHeap(D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 7, D3D12_DESCRIPTOR_HEAP_FLAG_NONE);
    auto bind = heap->GetCPUDescriptorHandleForHeapStart();
    auto target = rtv->GetCPUDescriptorHandleForHeapStart();
    UINT inc = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
    std::vector<ComPtr<ID3D12Resource>> resources;
    auto resource = [&](D3D12_HEAP_TYPE kind, D3D12_RESOURCE_STATES initial, UINT length, bool render,
                        bool volume3d = false) {
        D3D12_HEAP_PROPERTIES props{};
        props.Type = kind;
        props.CreationNodeMask = props.VisibleNodeMask = 1;
        D3D12_RESOURCE_DESC desc{};
        desc.Dimension =
            length ? D3D12_RESOURCE_DIMENSION_BUFFER
                   : (volume3d ? D3D12_RESOURCE_DIMENSION_TEXTURE3D : D3D12_RESOURCE_DIMENSION_TEXTURE2D);
        desc.Width = length ? length : size;
        desc.Height = length ? 1 : size;
        desc.DepthOrArraySize = desc.MipLevels = desc.SampleDesc.Count = 1;
        desc.Format = length ? DXGI_FORMAT_UNKNOWN : format;
        if (length)
            desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        if (render)
            desc.Flags = D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        ComPtr<ID3D12Resource> item;
        CHECK(device->CreateCommittedResource(&props, D3D12_HEAP_FLAG_NONE, &desc, initial, nullptr,
                                              IID_PPV_ARGS(&item)));
        resources.push_back(item);
        return item.Get();
    };
    auto barrier = [&](ID3D12Resource* r, D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after) {
        D3D12_RESOURCE_BARRIER b{};
        b.Transition = {r, D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES, before, after};
        cmd->ResourceBarrier(1, &b);
    };
    auto linear = [](ID3D12Resource* r, UINT pos) {
        D3D12_TEXTURE_COPY_LOCATION l{};
        l.pResource = r;
        l.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        l.PlacedFootprint = {pos, {format, size, size, 1, pitch}};
        return l;
    };
    auto image = [](ID3D12Resource* r) {
        D3D12_TEXTURE_COPY_LOCATION l{};
        l.pResource = r;
        l.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        return l;
    };
    auto upload = resource(D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ, data.size(), false);
    void* ptr{};
    CHECK(upload->Map(0, nullptr, &ptr));
    memcpy(ptr, data.data(), data.size());
    upload->Unmap(0, nullptr);
    for (UINT i = 0; i < cbCount; ++i) {
        D3D12_CONSTANT_BUFFER_VIEW_DESC cb{upload->GetGPUVirtualAddress() + i * cbSize, cbSize};
        device->CreateConstantBufferView(&cb, bind);
        bind.ptr += inc;
    }
    for (UINT i = 0; i < srvCount; ++i) {
        UINT offset = cbCount * cbSize + i * texBytes;
        D3D12_SHADER_RESOURCE_VIEW_DESC srv{};
        srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        if (i > volume && i <= volume + 3) {
            srv.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
            srv.Buffer.FirstElement = offset / 16;
            srv.Buffer.NumElements = texBytes / 16;
            srv.Buffer.StructureByteStride = 16;
            device->CreateShaderResourceView(upload, &srv, bind);
        } else {
            auto texture =
                resource(D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COPY_DEST, 0, false, i == volume);
            auto src = linear(upload, offset);
            auto dest = image(texture);
            cmd->CopyTextureRegion(&dest, 0, 0, 0, &src, nullptr);
            barrier(texture, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
            srv.Format = format;
            srv.ViewDimension = i == volume ? D3D12_SRV_DIMENSION_TEXTURE3D : D3D12_SRV_DIMENSION_TEXTURE2D;
            if (i == volume)
                srv.Texture3D.MipLevels = 1;
            else if (hair && i == 35) {
                srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
                srv.Texture2DArray.MipLevels = 1;
                srv.Texture2DArray.ArraySize = 1;
            }
            else
                srv.Texture2D.MipLevels = 1;
            device->CreateShaderResourceView(texture, &srv, bind);
        }
        bind.ptr += inc;
    }
    ID3D12Resource* targets[7];
    D3D12_CPU_DESCRIPTOR_HANDLE handles[7];
    for (UINT i = 0; i < 7; ++i) {
        targets[i] = resource(D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_RENDER_TARGET, 0, true);
        device->CreateRenderTargetView(targets[i], nullptr, target);
        handles[i] = target;
        target.ptr += device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
    }
    cmd->OMSetRenderTargets(7, handles, FALSE, nullptr);
    D3D12_VIEWPORT vp{0, 0, (float)size, (float)size, 0, 1};
    D3D12_RECT rect{0, 0, size, size};
    cmd->RSSetViewports(1, &vp);
    cmd->RSSetScissorRects(1, &rect);
    cmd->SetPipelineState(pipeline.Get());
    cmd->SetGraphicsRootSignature(signature.Get());
    ID3D12DescriptorHeap* heaps[] = {heap.Get()};
    cmd->SetDescriptorHeaps(1, heaps);
    cmd->SetGraphicsRootDescriptorTable(0, heap->GetGPUDescriptorHandleForHeapStart());
    cmd->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    cmd->DrawInstanced(3, 1, 0, 0);
    auto readback = resource(D3D12_HEAP_TYPE_READBACK, D3D12_RESOURCE_STATE_COPY_DEST, texBytes * 7, false);
    for (UINT i = 0; i < 7; ++i) {
        barrier(targets[i], D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
        auto src = image(targets[i]);
        auto dst = linear(readback, i * texBytes);
        cmd->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
    }
    CHECK(cmd->Close());
    ID3D12CommandList* lists[] = {cmd.Get()};
    queue->ExecuteCommandLists(1, lists);
    ComPtr<ID3D12Fence> fence;
    CHECK(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)));
    HANDLE done = CreateEvent(nullptr, FALSE, FALSE, nullptr);
    if (!done)
        throw std::runtime_error("Event failed");
    CHECK(fence->SetEventOnCompletion(1, done));
    CHECK(queue->Signal(fence.Get(), 1));
    if (WaitForSingleObject(done, 15000) != WAIT_OBJECT_0)
        throw std::runtime_error("Timed out");
    CloseHandle(done);
    CHECK(device->GetDeviceRemovedReason());
    CHECK(readback->Map(0, nullptr, &ptr));
    std::ofstream stream(argv[5], std::ios::binary);
    if (!stream.write((const char*)ptr, texBytes * 7))
        throw std::runtime_error("Output failed");
    readback->Unmap(0, nullptr);
    return 0;
} catch (const std::exception& e) {
    fprintf(stderr, "%s\n", e.what());
    return 1;
}
