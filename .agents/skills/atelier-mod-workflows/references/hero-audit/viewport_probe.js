window.atelierHeroAudit = {
  state() {
    return {
      skin: meshSkin, colour: currentSkin, shape: lobbyShape,
      load: $('viewport-loading-slot').dataset.amState,
      message: $('viewport-loading-msg').textContent,
      status: $('viewport-status').textContent,
      busy: modelLoading || Boolean(materialTask) || Boolean(animation?.loading()),
      formsLoading: lobbyFormsLoading,
      visible: objects.some(o => o.kind !== 'weapon' && o.loaded && o.root.visible),
    };
  },
  details() {
    const context = renderer.getContext();
    const driver = context.getExtension('WEBGL_debug_renderer_info');
    const abilityWeapons = typeof showAbilityWeapons !== 'undefined' && showAbilityWeapons;
    const visibleMaterials = new Set();
    modelRoot.traverseVisible(node => {
      if (!node.isMesh) return;
      for (const material of Array.isArray(node.material) ? node.material : [node.material]) {
        if (material?.visible && !material.userData.heldDuplicate &&
            (!material.userData.previewAbilityWeapon || abilityWeapons)) visibleMaterials.add(material);
      }
    });
    return {
      animation: $('viewport-animation').value,
      abilityWeapons,
      pbr: typeof pbrDetailOn !== 'undefined' && Boolean(pbrDetailOn),
      renderer: context.getParameter(driver?.UNMASKED_RENDERER_WEBGL ?? context.RENDERER),
      objects: objects.map((object, i) => ({
        name: object.name, kind: object.kind, path: meshMeta[i]?.game_rel,
        visible: object.root.visible, loaded: object.loaded, binding: object.binding?.kind,
        socket: object.binding?.socket?.node?.name, hand: object.hand,
        attachesTo: object.binding?.body?.name,
      })),
      materials: Object.entries(matsByName).map(([name, instances]) => {
        const info = matData[name] || {};
        return {
          name, mesh: info.mesh_game_rel, slot: info.slot_name, slotIndex: info.slot_index, path: info.game_rel,
          previewPath: info.preview_game_rel, shader: info.surface?.shader_master || info.surface?.parent,
          abilityWeapon: Boolean(info.preview_ability_weapon), blend: info.surface?.blend_mode,
          warning: info.material_warning || info.mapping_error || info.material_error,
          uses: instances.map(m => ({
            visible: visibleMaterials.has(m), painted: Boolean(m.map),
            emission: Boolean(m.emissiveMap), alpha: Boolean(m.alphaMap), effect: m.translucency?.kind,
          })),
        };
      }),
    };
  },
  freeze(seconds) {
    animation.pause();
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    lastFrame = 0;
    animation.seek(seconds);
    syncAttachments();
  },
  async png() {
    const model = generation;
    const started = performance.now();
    // Named views deliberately preserve an artist's zoom. An audit needs
    // the whole frozen pose, including a new body or an off-centre weapon.
    inspection.frame(true);
    controls.update();
    // An interactive pass can yield before drawing to prepare shaders and
    // upload maps. Read back in the same task as the successful draw.
    for (;;) {
      if (model !== generation) throw Error('Model changed during capture');
      if (renderer.getContext().isContextLost()) throw Error('WebGL context lost during capture');
      const frame = renderer.info.render.frame;
      inspection.render();
      if (renderer.info.render.frame !== frame)
        return renderer.domElement.toDataURL('image/png').split(',', 2)[1];
      if (performance.now() - started > 15000) throw Error('No viewer frame submitted during capture');
      await new Promise(requestAnimationFrame);
    }
  },
};
