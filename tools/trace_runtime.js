// Bounded observation only. CONFIG is supplied by trace_runtime.py after
// executable/code checks and native table validation. No native calls or
// explicit memory writes; Interceptor's temporary detours unload on detach.
const gameModule = Process.getModuleByName('Blood root.exe');
const rh = ptr(CONFIG.runheader);
let hooks = [];
let calls = 0;
let sequence = 0;
let timer = null;
const newborns = new Map();
const lifetimes = new Map();
const battleEnemies = new Map((CONFIG.enemies || []).map(o => [o.num, {
  address: ptr(o.addr), generation: o.creation_id}]));
let previousGlobals = null;

function details(address) {
  const p = ptr(address), row = object(p), oil = p.add(0x1c).readPointer();
  row.qualifiers = Array.from({length: 8}, (_,i) => oil.add(0x4a + 2*i).readS16()).filter(n => n >= 0);
  row.values = [];
  const offset = p.add(0x80).readU32();
  if (offset && offset < p.add(4).readU32()) {
    const array = p.add(offset).readPointer(), count = p.add(offset + 4).readU32();
    if (count > 1024) throw new Error('value array exceeds bound');
    row.value_flags = p.add(offset + 0x68).readU32();
    row.values = Array.from({length: count}, (_,i) => {
      const v = array.add(i*16), tag = v.readU32();
      const value = tag === 0 ? v.add(8).readS32() : tag === 2 ? v.add(8).readDouble() : null;
      return {index: i, tag, value: Number.isFinite(value) ? value : null};
    });
  }
  return row;
}

function globalChanges() {
  let app = rh.add(0x18).readPointer();
  const seen = new Set();
  for (let depth = 0; depth < 16; depth++) {
    const key = app.toString();
    if (seen.has(key)) throw new Error('cyclic global owner chain');
    seen.add(key);
    const parent = app.add(0x1a8).readPointer();
    if (!app.add(0x24c).readU32() || parent.isNull()) break;
    app = parent;
    if (depth === 15) throw new Error('global owner chain exceeds bound');
  }
  const count = app.add(0x264).readU32(), array = app.add(0x268).readPointer();
  if (count > 4096) throw new Error('battle global capture exceeds 4096-value bound');
  const raw = array.readByteArray(count*16), data = new Uint8Array(raw), view = new DataView(raw);
  const changed = [];
  for (let i = 0; i < count; i++) {
    const start = i*16;
    if (previousGlobals && previousGlobals.length >= start+16 &&
        data.subarray(start,start+16).every((n,j) => n === previousGlobals[start+j])) continue;
    const tag = view.getUint32(start,true);
    const value = tag === 0 ? view.getInt32(start+8,true) : tag === 2 ? view.getFloat64(start+8,true) : null;
    changed.push({index: i, tag, value: Number.isFinite(value) ? value : null,
      raw_hex: Array.from(data.subarray(start,start+16),n=>n.toString(16).padStart(2,'0')).join('')});
  }
  previousGlobals = data;
  if (changed.length) send({kind: 'global_changes', time_ms: Date.now(), loop: rh.add(0xd0).readU32(),
    owner: app.toString(), array: array.toString(), count, changes: changed});
}

function object(address) {
  const p = ptr(address);
  return {address: p.toString(), slot: p.readS16(), oi: p.add(0x12).readS16(),
    generation: p.add(0x1a).readU16(), runheader: p.add(8).readPointer().toString(),
    x: p.add(0x4c).readS32(), y: p.add(0x54).readS32()};
}

function sample() {
  const result = {kind: 'sample', sequence: sequence++, time_ms: Date.now(),
    loop: rh.add(0xd0).readU32(), objects: []};
  if (!rh.add(0x1c).readPointer().equals(ptr(CONFIG.frame))) {
    send({kind: 'context_changed', sequence: result.sequence, time_ms: result.time_ms});
    return;
  }
  for (const expected of CONFIG.objects) {
    try {
      const p = ptr(expected.addr);
      const row = object(p);
      if (row.slot !== expected.num || row.generation !== expected.creation_id ||
          row.oi !== expected.oi || !p.add(8).readPointer().equals(rh)) {
        result.objects.push({address: p.toString(), status: 'identity_changed'});
        continue;
      }
      const offset = p.add(0x80).readU32();
      const values = p.add(offset).readPointer();
      const count = p.add(offset + 4).readU32();
      row.flags = p.add(0x7c).readU16();
      row.value_flags = p.add(offset + 0x68).readU32();
      row.value_count = count;
      row.values_pointer = values.toString();
      row.values = [];
      if (count > 1024) throw new Error('value count exceeds profile bound');
      for (let index = 0; index < count; index++) {
        const record = values.add(index * 16);
        const tag = record.readU32();
        const value = tag === 0 ? record.add(8).readS32() :
          tag === 2 ? record.add(8).readDouble() : null;
        row.values.push({index, tag, value: Number.isFinite(value) ? value : null});
      }
      result.objects.push(row);
    } catch (error) {
      result.objects.push({address: ptr(expected.addr).toString(), error: String(error)});
    }
  }
  send(result);
  if (CONFIG.capture_battle) {
    try {globalChanges();} catch (error) {send({kind:'probe_error', phase:'globals', error:String(error)});}
  }
}

hooks.push(Interceptor.attach(gameModule.base.add(0x26390), {
  onEnter() {
    this.record = null;
    try {
      const current = gameModule.base.add(0x9e5dc).readPointer();
      if (!current.equals(rh) || calls >= (CONFIG.creation_limit || 256) ||
          !rh.add(0x1c).readPointer().equals(ptr(CONFIG.frame))) return;
      const sp = this.context.esp;
      this.record = {kind: 'create', thread_id: Process.getCurrentThreadId(),
        time_ms: Date.now(), loop: rh.add(0xd0).readU32(),
        hfii: this.context.ecx.toUInt32() & 0xffff,
        oi: this.context.edx.toUInt32() & 0xffff,
        x: sp.add(4).readS32(), y: sp.add(8).readS32(),
        current_group_offset: rh.add(0xe0).readPointer().sub(rh.add(0x88).readPointer()).toString(),
        direction: sp.add(12).readS32(), flags: sp.add(16).readU32(),
        layer: sp.add(20).readS32(), requested_slot: sp.add(24).readS32(),
        return_rva: this.returnAddress.sub(gameModule.base).toString()};
    } catch (error) { send({kind: 'probe_error', error: String(error)}); }
  },
  onLeave(retval) {
    if (!this.record) return;
    calls++;
    this.record.returned_slot = retval.toInt32();
    try {
      if (this.record.returned_slot >= 0) {
        const table = rh.add(0x1278).readPointer();
        const address = table.add(this.record.returned_slot * 8).readPointer();
        this.record.created = object(address);
        if (CONFIG.capture_spawned) newborns.set(this.record.returned_slot, {
          address, generation: this.record.created.generation, loop: this.record.loop,
          hfii: this.record.hfii, snapshots: 0});
        if (CONFIG.capture_battle) lifetimes.set(this.record.returned_slot, {
          address, generation: this.record.created.generation, oi: this.record.oi});
      }
    } catch (error) { this.record.error = String(error); }
    send(this.record);
  }
}));

if (CONFIG.capture_spawned) hooks.push(Interceptor.attach(gameModule.base.add(0x27a50), {
  onEnter() {
    if (!gameModule.base.add(0x9e5dc).readPointer().equals(rh) ||
        !rh.add(0x1c).readPointer().equals(ptr(CONFIG.frame))) return;
    const loop = rh.add(0xd0).readU32(), table = rh.add(0x1278).readPointer();
    for (const [slot, expected] of newborns) {
      try {
        const p = table.add(slot * 8).readPointer();
        if (!p.equals(expected.address) || p.add(0x1a).readU16() !== expected.generation ||
            loop - expected.loop > 5 || expected.snapshots >= 6) {
          newborns.delete(slot); continue;
        }
        const row = object(p), oil = p.add(0x1c).readPointer();
        row.kind = 'newborn_after_events'; row.loop = loop; row.hfii = expected.hfii;
        row.time_ms = Date.now(); row.object_type = p.add(0x18).readS16();
        row.qualifiers = Array.from({length: 8}, (_,i) => oil.add(0x4a + 2*i).readS16()).filter(n => n >= 0);
        if (CONFIG.capture_battle && row.qualifiers.includes(3)) battleEnemies.set(slot, expected);
        row.values = []; row.value_flags = null;
        const offset = p.add(0x80).readU32();
        if (offset && offset < p.add(4).readU32()) {
          const array = p.add(offset).readPointer(), count = p.add(offset + 4).readU32();
          if (count > 1024) throw new Error('newborn value count exceeds bound');
          row.value_flags = p.add(offset + 0x68).readU32();
          row.values = Array.from({length: count}, (_,i) => {
            const v = array.add(i*16), tag = v.readU32();
            const value = tag === 0 ? v.add(8).readS32() : tag === 2 ? v.add(8).readDouble() : null;
            return {index: i, tag, value: Number.isFinite(value) ? value : null};
          });
        }
        expected.snapshots++;
        send(row);
      } catch (error) {
        newborns.delete(slot);
        send({kind: 'probe_error', error: String(error), slot, phase: 'newborn_after_events'});
      }
    }
  }
}));

if (CONFIG.capture_battle) {
  hooks.push(Interceptor.attach(gameModule.base.add(0x1e1a0), {
    onEnter(args) {
      this.observation = null;
      try {
        if (!gameModule.base.add(0x9e5dc).readPointer().equals(rh) ||
            !rh.add(0x1c).readPointer().equals(ptr(CONFIG.frame))) return;
        const event = args[0];
        if (event.add(0x10).readU16() !== 50 || event.add(0x12).readU16() !== 7) return;
        const targets = [];
        const table = rh.add(0x1278).readPointer();
        for (const [slot, expected] of battleEnemies) {
          const p = table.add(slot*8).readPointer();
          if (!p.equals(expected.address) || p.add(0x1a).readU16() !== expected.generation) continue;
          const row = details(p);
          if (row.values.length > 7) targets.push(row);
        }
        this.observation = {kind:'enemy_value7_subtract', loop:rh.add(0xd0).readU32(),
          time_ms:Date.now(), event_oi:event.add(6).readU16(),
          event_offset:event.sub(rh.add(0x88).readPointer()).toString(), before:targets};
      } catch (error) {send({kind:'probe_error', phase:'enemy_subtract', error:String(error)});}
    },
    onLeave() {
      if (!this.observation) return;
      const changed = [];
      for (const row of this.observation.before) {
        try {
          const p = ptr(row.address), now = details(p);
          if (now.generation === row.generation && now.values.length > 7 &&
              row.values[7].value !== now.values[7].value) changed.push({before:row,after:now});
        } catch (error) {send({kind:'probe_error', phase:'enemy_subtract_after', error:String(error)});}
      }
      if (changed.length) {this.observation.changes=changed; delete this.observation.before; send(this.observation);}
    }
  }));
  hooks.push(Interceptor.attach(gameModule.base.add(0x26bf0), {
    onEnter() {
      try {
        if (!gameModule.base.add(0x9e5dc).readPointer().equals(rh) ||
            !rh.add(0x1c).readPointer().equals(ptr(CONFIG.frame))) return;
        const slot=this.context.ecx.toInt32(), expected=lifetimes.get(slot)||battleEnemies.get(slot);
        if (!expected) return;
        const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();
        if (!p.equals(expected.address)||p.add(0x1a).readU16()!==expected.generation) return;
        const row=details(p); row.kind='native_destroy'; row.time_ms=Date.now(); row.loop=rh.add(0xd0).readU32();
        row.group_offset=rh.add(0xe0).readPointer().sub(rh.add(0x88).readPointer()).toString();
        row.teardown_flag=this.context.edx.toInt32(); send(row);
        lifetimes.delete(slot); battleEnemies.delete(slot);
      } catch(error) {send({kind:'probe_error', phase:'destruction', error:String(error)});}
    }
  }));
}

for (const [name, rva] of [['set_lives', 0x28a70], ['add_lives', 0x28b10], ['sub_lives', 0x28bc0]]) {
  hooks.push(Interceptor.attach(gameModule.base.add(rva), {
    onEnter(args) {
      this.record = null;
      try {
        if (!gameModule.base.add(0x9e5dc).readPointer().equals(rh) ||
            !rh.add(0x1c).readPointer().equals(ptr(CONFIG.frame))) return;
        const event = args[0];
        const player = event.add(6).readS16();
        if (player < 0 || player >= 4) return;
        const lives = rh.add(0x18).readPointer().add(0x258).readPointer().add(player * 4);
        this.lives = lives;
        this.record = {kind: name, player_index: player, thread_id: Process.getCurrentThreadId(),
          time_ms: Date.now(), loop: rh.add(0xd0).readU32(), before: ~lives.readS32(),
          event_address: event.toString(), event_offset: event.sub(rh.add(0x88).readPointer()).toString()};
      } catch (error) { send({kind: 'probe_error', error: String(error)}); }
    },
    onLeave() {
      if (this.record) {
        this.record.after = ~this.lives.readS32();
        send(this.record);
      }
    }
  }));
}
timer = setInterval(sample, 100);
rpc.exports = {
  stop() {
    if (timer !== null) clearInterval(timer);
    timer = null;
    for (const hook of hooks) hook.detach();
    hooks = [];
    return {creation_calls_retained: calls, samples: sequence, hooks_detached: true};
  }
};
send({kind: 'ready', pid: Process.id, runheader: rh.toString(), module_base: gameModule.base.toString()});
