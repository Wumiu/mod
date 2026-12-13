/* Small, separate movement controller for the bounded native P2 experiment.
 * Coordinates use the native body's hotspot (its feet), not screen pixels.
 * This does not implement combat, the original abilities, or networking.
 */
(function (root) {
  'use strict';
  // jumpSpeed 9.6 raises the offline flat jump from 95 to 97 pixels, so the
  // 96-pixel platform the original can reach is no longer one pixel short.
  // coyoteTicks/jumpBufferTicks are input tolerances, not extra height.
  const DEFAULTS = Object.freeze({acceleration: 0.65, braking: 0.8,
    speed: 4, gravity: 0.45, fallSpeed: 12, jumpSpeed: 9.6, stepHeight: 6,
    coyoteTicks: 4, jumpBufferTicks: 4});

  function initial(x, y) {
    if (!Number.isInteger(x) || !Number.isInteger(y)) throw new Error('integer coordinates required');
    return {x, y, vx: 0, vy: 0, remainderX: 0, remainderY: 0,
      grounded: false, jumpHeld: false, coyote: 0, jumpBuffer: 0, tick: 0};
  }

  function approach(value, target, amount) {
    return value < target ? Math.min(value + amount, target) : Math.max(value - amount, target);
  }

  function step(previous, input, blocked, options = DEFAULTS) {
    if (![-1, 0, 1].includes(input.axis) || typeof input.jump !== 'boolean')
      throw new Error('axis must be -1/0/1 and jump must be boolean');
    const s = {...previous};
    const wasGrounded = !!s.grounded;
    s.grounded = blocked(s.x, s.y + 1, {axis: 'y', direction: 1, previousX: s.x, previousY: s.y});
    const jumpPressed = input.jump && !s.jumpHeld;
    s.jumpHeld = input.jump;
    s.coyote = s.grounded ? (options.coyoteTicks || 0) :
      Math.max(0, (wasGrounded ? (options.coyoteTicks || 0) : (s.coyote || 0)) - 1);
    s.jumpBuffer = jumpPressed ? (options.jumpBufferTicks || 0) :
      Math.max(0, (s.jumpBuffer || 0) - 1);
    if (s.jumpBuffer > 0 && (s.grounded || s.coyote > 0)) {
      s.vy = -options.jumpSpeed;
      s.grounded = false;
      s.coyote = 0;
      s.jumpBuffer = 0;
    } else if (s.grounded) {
      // A confirmed resting contact cancels fractional falling too. Applying
      // gravity again here made a standing native body creep down when a later
      // collision query in the same update returned a different cached result.
      s.vy = 0;s.remainderY = 0;
    }
    s.vx = approach(s.vx, input.axis * options.speed,
      input.axis ? options.acceleration : options.braking);
    if(!s.grounded)s.vy = Math.min(s.vy + options.gravity, options.fallSpeed);

    for (const axis of ['x', 'y']) {
      if(axis==='y'&&s.grounded&&s.x!==previous.x&&
          !blocked(s.x,s.y+1,{axis:'y',direction:1,previousX:s.x,previousY:s.y})){
        let settled=false;
        // A short, swept downward adjustment follows a ramp. A larger gap is
        // a ledge and must use normal falling instead of snapping through air.
        const downHeight=options.stepDownHeight===undefined?options.stepHeight:options.stepDownHeight;
        for(let distance=2;distance<=(downHeight||0)+1;distance++){
          if(blocked(s.x,s.y+distance,{axis:'y',direction:1,previousX:s.x,previousY:s.y+distance-1})){
            s.y+=distance-1;settled=true;break;
          }
        }
        if(!settled){s.grounded=false;s.vy=options.gravity;}
      }
      const velocity = axis === 'x' ? 'vx' : 'vy';
      const remainder = axis === 'x' ? 'remainderX' : 'remainderY';
      const distance = s[velocity] + s[remainder];
      const pixels = Math.trunc(distance);
      s[remainder] = distance - pixels;
      if (!Number.isFinite(distance) || Math.abs(pixels) > 64) throw new Error('movement exceeds bound');
      const direction = Math.sign(pixels);
      for (let i = 0; i < Math.abs(pixels); i++) {
        const x = s.x + (axis === 'x' ? direction : 0);
        const y = s.y + (axis === 'y' ? direction : 0);
        if (blocked(x, y, {axis, direction, previousX: s.x, previousY: s.y})) {
          let stepped=false;
          if(axis==='x'&&s.grounded&&s.vy===0){
            for(let rise=1;rise<=(options.stepHeight||0);rise++){
              const raised=s.y-rise;
              // Sweep the head upward before crossing the ramp edge, then
              // require real support at the proposed landing height.
              if(blocked(s.x,raised,{axis:'y',direction:-1,previousX:s.x,previousY:raised+1}))break;
              if(!blocked(x,raised,{axis:'x',direction,previousX:s.x,previousY:raised})&&
                  blocked(x,raised+1,{axis:'y',direction:1,previousX:x,previousY:raised})){
                s.x=x;s.y=raised;s.remainderY=0;stepped=true;break;
              }
            }
          }
          if(stepped)continue;
          s[velocity] = 0;
          s[remainder] = 0;
          if (axis === 'y' && direction > 0) s.grounded = true;
          break;
        }
        s.x = x; s.y = y;
      }
    }
    s.tick++;
    return s;
  }

  class InputMailbox {
    constructor(timeoutMs = 250) {
      if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) throw new Error('invalid input timeout');
      this.timeoutMs = timeoutMs; this.sequence = -1;
      this.updatedAt = -Infinity; this.input = {axis: 0, jump: false};
    }
    accept(packet, now) {
      if (!Number.isSafeInteger(packet.sequence) || packet.sequence < 0 ||
          ![-1, 0, 1].includes(packet.axis) || typeof packet.jump !== 'boolean' ||
          !Number.isFinite(now)) throw new Error('invalid input packet');
      if (packet.sequence <= this.sequence) return false;
      this.sequence = packet.sequence; this.updatedAt = now;
      this.input = {axis: packet.axis, jump: packet.jump};
      return true;
    }
    read(now) {
      if (!Number.isFinite(now)) throw new Error('invalid input clock');
      return now < this.updatedAt || now - this.updatedAt > this.timeoutMs ?
        {axis: 0, jump: false} : {...this.input};
    }
  }

  const api = {DEFAULTS, initial, step, InputMailbox};
  root.LocalPlayerControl = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
