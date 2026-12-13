/* Ownership checks shared by native actor routing and offline regression tests. */
(function(root) {
  'use strict';
  function identity(slot, generation) {
    if (!Number.isInteger(slot) || slot < 0 || slot > 32767 ||
        !Number.isInteger(generation) || generation < 0 || generation > 65535)
      throw new Error('invalid native identity');
    return generation + ':' + slot;
  }
  class Ownership {
    constructor(groups) { this.groups = new Set(groups); this.roots = new Map(); }
    add(slot, generation, owner) {
      if (typeof owner !== 'string' || !owner) throw new Error('owner required');
      const key = identity(slot, generation);
      if (this.roots.has(key)) throw new Error('duplicate owned root');
      this.roots.set(key, owner);
    }
    remove(slot, generation) { this.roots.delete(identity(slot, generation)); }
    selected(evidence) {
      if (!this.groups.has(evidence.groupOffset) || !evidence.sameSelectionEvent ||
          evidence.selectedCount !== 1 || !evidence.live || evidence.destroying) return null;
      return this.roots.get(identity(evidence.slot, evidence.generation)) || null;
    }
  }
  class Trigger {
    constructor(cooldownTicks = 24) { this.held = false; this.nextTick = 0; this.cooldownTicks = cooldownTicks; }
    read(pressed, tick) {
      if (typeof pressed !== 'boolean' || !Number.isSafeInteger(tick) || tick < 0)
        throw new Error('invalid attack input');
      const fire = pressed && !this.held && tick >= this.nextTick;
      this.held = pressed;
      if (fire) this.nextTick = tick + this.cooldownTicks;
      return fire;
    }
  }
  const api = {identity, Ownership, Trigger}; root.ActorScopeCore = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
