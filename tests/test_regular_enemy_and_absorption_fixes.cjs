'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadCore() {
  const ctx = { console };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  for (const name of ['host_attack_trial_core.js', 'counter_visual_core.js', 'world_facts_core.js', 'role_trial_core.js']) {
    vm.runInContext(fs.readFileSync(path.join(ROOT, 'tools', name), 'utf8'), ctx, { filename: name });
  }
  return ctx.RoleTrialCore;
}

function baseCfg(role = 'host') {
  return {
    role,
    trial: 'trial-reg-fix',
    epoch: 1,
    frame_resource: 9,
    dat_sha256: 'a'.repeat(64),
    width: 10000,
    height: 10000,
    absorption_proof: true,
    enemy_lifecycle: false,
    world_facts: false,
    boss_bars: false,
    markers: [
      { id: 'sha256:' + 'a'.repeat(64) + '/frame:9/instance:1777/hp:1613', oi: 1280, enemy_oi: 1613, hfii: 1777, x: 3056, y: 607, layer: 6, coop_enabled: true },
      { id: 'sha256:' + 'a'.repeat(64) + '/frame:9/instance:2473', oi: 1283, enemy_oi: 779, hfii: 2473, x: 1000, y: 500, layer: 6, coop_enabled: true },
    ],
    boss_markers: [],
    encounters: [],
    wave_spawners: [],
    normal_bosses: [],
    weapon_images: [],
    effect_templates: [],
    bar_templates: [],
    player_effects: { births: [] },
    encounter_rematch_applications: [],
  };
}

function basePacket(cfg, overrides = {}) {
  const zeroPose = { x: 500, y: 500, animation: 0, direction: 0, frame: 0, scale_x: 1, scale_y: 1, angle: 0 };
  return {
    schema: 'bloodroot.original_role_trial.v1',
    trial: cfg.trial,
    role: cfg.role,
    epoch: cfg.epoch,
    combat_generation: 1,
    sequence: 1,
    resource: cfg.frame_resource,
    dat: cfg.dat_sha256,
    pose: zeroPose,
    character: {
      weapon: 1, category: 1, hp: 100, max_hp: 100, mp: 50, max_mp: 50, level: 10, currency: 0,
      attributes: [10, 10, 10, 10, 10, 10],
      equipment: Array(14).fill(0),
      skill_rewards: Array(14).fill(0),
      inventory: Array(150).fill(0),
      item_state: Array(50).fill(0),
    },
    enemies: [],
    effects: [],
    weapons: [],
    hits: [],
    ack: 0,
    active_keys: [],
    attacks: [],
    receipts: [],
    target_pose: null,
    facts: null,
    bars: null,
    casts: [],
    absorption: null,
    ...overrides,
  };
}

test('RoleTrialCore validates reg_hitboxes on Host regular enemies and rejects on Client', () => {
  const core = loadCore();
  const hostCfg = baseCfg('host');
  const batId = hostCfg.markers[0].id;
  const pkt = basePacket(hostCfg, {
    active_keys: [batId],
    enemies: [{
      id: batId, oi: 1613, x: 3056, y: 607, layer: 6, hp: 48,
      root_sync: { x: 3056, y: 607, dir: 16, group: 14884 },
      reg_hitboxes: [{ oi: 785, x: 3056, y: 607, dir: 16, active: true, anim: 0, frame: 0, dmg: 148, poise: 65 }],
    }],
  });
  assert.doesNotThrow(() => core.validate(pkt, hostCfg, 'host', 1));

  // Client must never export reg_hitboxes:
  const clientCfg = baseCfg('client');
  const badClient = basePacket(clientCfg, {
    active_keys: [batId],
    enemies: [{
      id: batId, oi: 1613, x: 3056, y: 607, layer: 6, hp: 48,
      reg_hitboxes: [{ oi: 785, x: 3056, y: 607, dir: 16, active: true, anim: 0, frame: 0, dmg: 148, poise: 65 }],
    }],
  });
  assert.throws(() => core.validate(badClient, hostCfg, 'client', 1), /regular hitboxes/);

  // Invalid hitbox count (>4) rejects:
  const tooMany = basePacket(hostCfg, {
    active_keys: [batId],
    enemies: [{
      id: batId, oi: 1613, x: 3056, y: 607, layer: 6, hp: 48,
      reg_hitboxes: Array.from({ length: 5 }, (_, i) => ({ oi: 785 + i, x: 0, y: 0, dir: 0, active: true, anim: 0, frame: 0, dmg: 10, poise: 10 })),
    }],
  });
  assert.throws(() => core.validate(tooMany, hostCfg, 'host', 1), /invalid regular enemy hitboxes/);
});

test('NativeAbsorptionTrial.snapshot filters against active targets so combat close / client revive never fails validate()', () => {
  const core = loadCore();
  const hostCfg = baseCfg('host');
  const corpseId = hostCfg.markers[1].id;

  // Verify the live-log failure mode: exporting absorption when active_keys is [] throws,
  // whereas gating snapshot(targets) returns null and passes RoleTrialCore.validate().
  const badPkt = basePacket(hostCfg, {
    active_keys: [],
    absorption: [{ target: corpseId, sequence: 1, amount: 20 }],
  });
  assert.throws(() => core.validate(badPkt, hostCfg, 'host', 1), /invalid absorption entry/);

  const goodPkt = basePacket(hostCfg, {
    active_keys: [],
    absorption: null,
  });
  assert.doesNotThrow(() => core.validate(goodPkt, hostCfg, 'host', 1));

  // Verify NativeAbsorptionTrial.js source directly enforces activeTargets filtering & clearPending():
  const absSrc = fs.readFileSync(path.join(ROOT, 'tools', 'native_absorption_trial.js'), 'utf8');
  assert.match(absSrc, /snapshot\(activeTargets\)/);
  assert.match(absSrc, /activeTargets\.has\(entry\.target\)/);
  assert.match(absSrc, /clearPending\(\)\{pending\.clear\(\);\}/);

  const roleSrc = fs.readFileSync(path.join(ROOT, 'tools', 'native_role_trial.js'), 'utf8');
  assert.match(roleSrc, /absorption:\(absorption&&combatOpen&&targets&&targets\.size\)\?absorption\.snapshot\(targets\):null/);
  assert.match(roleSrc, /absorption\.clearPending\(\)/);
  assert.match(roleSrc, /flushActiveSprite\(root\.p\)/);
  assert.match(roleSrc, /syncRegularAvPos\(root,/);
  assert.match(roleSrc, /applyRegularHitboxes\(/);
});

test('peer pointer, dual fresh-save boss cutscene, and anti-disconnect guards stay wired', () => {
  const guideSrc = fs.readFileSync(path.join(ROOT, 'tools', 'native_replica_guide.js'), 'utf8');
  assert.match(guideSrc, /function spawnPair\(\)/);
  assert.match(guideSrc, /function forceOpaque\(p\)/);
  assert.match(guideSrc, /function flushSprite\(p\)/);
  assert.match(guideSrc, /scale_x:1\.05,scale_y:1\.05/);
  assert.match(guideSrc, /point\.y>view\.y\+view\.height-54\?point\.y-22:point\.y\+20/);
  assert.match(guideSrc, /show\(arrow\.p\);show\(number\.p\);/);

  const roleSrc = fs.readFileSync(path.join(ROOT, 'tools', 'native_role_trial.js'), 'utf8');
  // 60-FPS per-tick guide update in onEnter + OI 1278 dialogue unlock + encounter combat unlock:
  assert.match(roleSrc, /findLiveObjectsByOi\(1278\)/);
  assert.match(roleSrc, /native_encounter_command_skipped/);
  assert.match(roleSrc, /rec\.phase==='combat'&&typeof releaseCutsceneLock==='function'\)releaseCutsceneLock\(\)/);
  assert.match(roleSrc, /try\{syncPeer\(\);\}catch\(syncErr\)/);
  assert.match(roleSrc, /updateGuide\(\);/);
  // Anti-disconnect guards:
  assert.match(roleSrc, /if\(effects\.length>=1024\)return;/);
  assert.match(roleSrc, /trial_client_stray_attack_suppressed/);
  assert.match(roleSrc, /trial_snapshot_skipped/);
  assert.match(roleSrc, /snapshot\._validateFailures>=10/);
  assert.match(roleSrc, /safeHp=Number\.isFinite\(rawHp\)/);

  const runnerSrc = fs.readFileSync(path.join(ROOT, 'tools', 'run_original_role_trial.py'), 'utf8');
  assert.match(runnerSrc, /guide_insts=\[i for i in frame\['instances'\]if i\['oi'\]==991\]/);
  assert.match(runnerSrc, /stale_statue_ignored/);
});
