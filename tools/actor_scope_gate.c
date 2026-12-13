/* Pinned x86 actor routing. Writable state is private memory supplied by JS.
 * No game fields or selections are changed here; only the resolver return value.
 */
#include <gum/guminterceptor.h>

typedef struct {
  guint32 oi, slot, generation, address;
} Binding;
typedef struct {
  guint32 enabled, rh, frame, current_rh_address, program, root_oil, root_oi;
  guint32 group_count, groups, binding_count, bindings, root_count, roots;
  guint32 expression_routes, action_routes, expression_calls, action_calls, thread_id;
  guint32 last_thread, rejected[12];
  guint32 manual_scope, source_address, source_slot, source_generation, source_oi, source_routes;
} Gate;
typedef struct { gpointer replacement; guint32 kind; } Invocation;
extern Gate gate;

static guint32 rd32(guint32 base, guint32 offset) {
  return *(guint32 *) (guintptr) (base + offset);
}
static guint16 rd16(guint32 base, guint32 offset) {
  return *(guint16 *) (guintptr) (base + offset);
}
guint32 gate_size(void) { return sizeof(Gate); }

gpointer actor_lookup(guint32 oi, guint32 thread_id) {
  Binding *bindings, *binding = NULL;
  guint32 i, oil = 0, root_oi = 0, slot, table, p, fixed, offset, matched = 0;
  gate.last_thread=thread_id;
  if (!gate.enabled || thread_id != gate.thread_id) {gate.rejected[0]++;return NULL;}
  bindings = (Binding *) (guintptr) gate.bindings;
  for (i=0; i<gate.binding_count && i<16; i++) {
    if (bindings[i].oi == oi) { binding = bindings+i; break; }
  }
  if (binding == NULL && !(gate.manual_scope && oi == 0x801f)) {gate.rejected[1]++;return NULL;}
  if (rd32(gate.current_rh_address,0) != gate.rh ||
      rd32(gate.rh,0x1c) != gate.frame) {gate.rejected[2]++;return NULL;}
  table = rd32(gate.rh,0x1278);
  if (gate.manual_scope) {
    if (oi == 0x801f) {
      guint32 source_oil, has_qualifier=0;
      if (gate.source_slot >= rd32(gate.rh,0x40)) return NULL;
      p=rd32(table,gate.source_slot*8);
      if(p==0 || p!=gate.source_address || rd16(p,0)!=gate.source_slot ||
         rd16(p,0x1a)!=gate.source_generation || rd16(p,0x12)!=gate.source_oi ||
         rd32(p,8)!=gate.rh || (rd16(p,0x7c)&1)) return NULL;
      source_oil=rd32(p,0x1c);
      for(i=0;i<8;i++)if(rd16(source_oil,0x4a+i*2)==31)has_qualifier=1;
      if(!has_qualifier)return NULL;
      gate.source_routes++;
      return (gpointer)(guintptr)p;
    }
    goto resolve_binding;
  }
  /* An owned selection left over from another ability must not authorize the
   * current event. Bind each admitted event to its exact native root family. */
  offset = rd32(gate.rh,0xe0) - gate.program;
  for (i=0; i<gate.group_count && i<65536; i++) {
    if (rd32(gate.groups,i*12) == offset) {
      root_oi=rd32(gate.groups,i*12+4);oil=rd32(gate.groups,i*12+8);matched=1;break;
    }
  }
  if(!matched || oil==0 || rd16(oil,0)!=root_oi){gate.rejected[6]++;return NULL;}
  slot = rd16(oil,2);
  if (slot >= rd32(gate.rh,0x40) || slot >= 32768 || rd32(oil,0x2c) != 1 ||
      rd32(oil,0x28) != rd32(gate.rh,0x11c)) {gate.rejected[3]++;return NULL;}
  table = rd32(gate.rh,0x1278);
  p = rd32(table,slot*8);
  if (p == 0 || rd16(p,0) != slot || rd32(p,8) != gate.rh ||
      rd16(p,0x12) != root_oi || rd32(p,0x1c) != oil || (rd16(p,0x7c)&1)) {gate.rejected[4]++;return NULL;}
  fixed = ((guint32)rd16(p,0x1a) << 16) | slot;
  matched=0;
  for (i=0; i<gate.root_count && i<16; i++) {
    if (rd32(gate.roots,i*4) == fixed) { matched=1; break; }
  }
  if (!matched) {gate.rejected[5]++;return NULL;}
  if (binding->slot >= rd32(gate.rh,0x40)) {gate.rejected[6]++;return NULL;}
resolve_binding:
  if(binding==NULL || binding->slot>=rd32(gate.rh,0x40))return NULL;
  p = rd32(table,binding->slot*8);
  if (p == 0 || p != binding->address || rd16(p,0) != binding->slot ||
      rd16(p,0x1a) != binding->generation || rd16(p,0x12) != oi ||
      rd32(p,8) != gate.rh || (rd16(p,0x7c)&1)) {gate.rejected[7]++;return NULL;}
  return (gpointer) (guintptr) p;
}

void expression_enter(GumInvocationContext *ic) {
  Invocation *data = GUM_IC_GET_INVOCATION_DATA(ic, Invocation);
  data->replacement=NULL;data->kind=1;gate.expression_calls++;
  if (gate.enabled && rd32(gate.current_rh_address,0) == gate.rh && rd32(gate.rh,0x1c) == gate.frame) {
    guint32 token=rd32(gate.rh,0x530);
    data->replacement=actor_lookup(rd16(token,6),gum_invocation_context_get_thread_id(ic));
  }
}
void action_enter(GumInvocationContext *ic) {
  Invocation *data = GUM_IC_GET_INVOCATION_DATA(ic, Invocation);
  guint32 index=(guint16)ic->cpu_context->ecx;
  data->replacement=NULL;data->kind=2;gate.action_calls++;
  if (gate.enabled && rd32(gate.current_rh_address,0) == gate.rh && rd32(gate.rh,0x1c) == gate.frame &&
      index < rd32(gate.rh,0x54)) {
    guint32 oil=rd32(gate.rh,0x58)+index*0x92;
    data->replacement=actor_lookup(rd16(oil,0),gum_invocation_context_get_thread_id(ic));
  }
}
void actor_leave(GumInvocationContext *ic) {
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic, Invocation);
  if (data->replacement != NULL) {
    gum_invocation_context_replace_return_value(ic,data->replacement);
    if (data->kind == 1) gate.expression_routes++; else gate.action_routes++;
  }
}
