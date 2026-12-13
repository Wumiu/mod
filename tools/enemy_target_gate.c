/* Coordinate-only enemy targeting; shared world and HP remain authoritative.
 * Native callback avoids crossing JS for every expression in the interpreter.
 */
#include <gum/guminterceptor.h>
typedef struct {
  guint32 enabled,rh,frame,current_rh_address,program,bank,group_count,groups;
  guint32 p1_address,p1_slot,p1_generation,p2_address,p2_slot,p2_generation;
  guint32 visual_address,visual_slot,visual_generation,lives,thread_id;
  guint32 queries,routes,ambiguous,stale;
  guint32 proxy_address,proxy_slot,proxy_generation;
  guint32 boss_group_count,boss_groups;
  guint32 boss_target_mode,active_boss_main_oi,active_boss_visual_oi,active_boss_hp_oi;
  guint32 boss_routes_p1,boss_routes_p2,extra_group_count,extra_groups;
} Targeting;
typedef struct { guint32 offset,count,indices; } Group;
typedef struct { gpointer replacement; } Invocation;
extern Targeting targeting;
static guint32 rd32(guint32 p,guint32 n){return *(guint32 *)(guintptr)(p+n);}
static guint16 rd16(guint32 p,guint32 n){return *(guint16 *)(guintptr)(p+n);}
static gint32 si32(guint32 p,guint32 n){return *(gint32 *)(guintptr)(p+n);}
guint32 targeting_size(void){return sizeof(Targeting);}
static guint32 valid(guint32 p,guint32 slot,guint32 generation,guint32 oi){
  guint32 table=rd32(targeting.rh,0x1278);
  return slot<rd32(targeting.rh,0x40)&&p&&rd32(table,slot*8)==p&&rd16(p,0)==slot&&
    rd16(p,0x1a)==generation&&rd16(p,0x12)==oi&&rd32(p,8)==targeting.rh&&!(rd16(p,0x7c)&1);
}
static guint32 is_active_boss_oi(guint32 oi){
  return oi!=0&&(oi==targeting.active_boss_main_oi||oi==targeting.active_boss_visual_oi||oi==targeting.active_boss_hp_oi);
}
static guint32 find_enemy_in_table(Group *rows,guint32 count,guint32 offset,guint32 table,guint32 require_q3,guint32 allow_multi){
  guint32 low=0,high=count,i,enemy=0;Group *row;
  if(!rows||!count)return 0;
  while(low<high){guint32 middle=(low+high)/2;if(rows[middle].offset<offset)low=middle+1;else high=middle;}
  if(low>=count||rows[low].offset!=offset)return 0;
  row=rows+low;
  for(i=0;i<row->count;i++){
    guint32 index=rd32(row->indices,i*4),oil,slot,p,j,sel_count,qualified=require_q3?0:1;
    if(index>=rd32(targeting.rh,0x54))return 0;
    oil=targeting.bank+index*0x92;slot=rd16(oil,2);sel_count=rd32(oil,0x2c);
    if(rd32(oil,0x28)!=rd32(targeting.rh,0x11c)||slot>=rd32(targeting.rh,0x40))continue;
    if(!allow_multi||targeting.boss_target_mode==0){
      if(sel_count!=1)continue;
    }else{
      if(sel_count<1)continue;
    }
    p=rd32(table,slot*8);
    if(!p||rd16(p,0)!=slot||rd32(p,8)!=targeting.rh||rd32(p,0x1c)!=oil||(rd16(p,0x7c)&1))continue;
    if(require_q3)for(j=0;j<8;j++)if(rd16(oil,0x4a+j*2)==3)qualified=1;
    if(!qualified)continue;
    if(allow_multi){
      guint32 oi=rd16(p,0x12);
      if(targeting.active_boss_main_oi&&oi==targeting.active_boss_main_oi)return p;
      if(!enemy)enemy=p;
      continue;
    }
    if(enemy&&enemy!=p){targeting.ambiguous++;return 0;}enemy=p;
  }
  /* Boss On-loop / Compare-two-general-values groups frequently evaluate X(748)/Y(748)
   * before any Boss OI condition selects on oil+0x28. When a Boss aggro lock is active,
   * resolve the live active Boss instance from oil+6 (same-type list head) so facing,
   * dash, and range checks honor boss_target_mode; regular mobs never match. */
  if(!enemy&&targeting.boss_target_mode!=0){
    guint32 cap=rd32(targeting.rh,0x40),oil_count=rd32(targeting.rh,0x54),active_match=0,fallback_match=0;
    for(i=0;i<row->count;i++){
      guint32 index=rd32(row->indices,i*4),oil,j,hops,qualified=require_q3?0:1;
      gint16 cur;
      if(index>=oil_count)return 0;
      oil=targeting.bank+index*0x92;
      if(rd32(oil,0x10)<1)continue;
      if(require_q3)for(j=0;j<8;j++)if(rd16(oil,0x4a+j*2)==3)qualified=1;
      if(!qualified)continue;
      cur=(gint16)rd16(oil,6);
      for(hops=0;cur>=0&&(guint32)cur<cap&&hops<8;hops++){
        guint32 p=rd32(table,(guint32)cur*8);
        if(!p||rd16(p,0)!=(guint32)cur||rd32(p,8)!=targeting.rh||rd32(p,0x1c)!=oil)break;
        if(!(rd16(p,0x7c)&1)){
          guint32 oi=rd16(p,0x12);
          if(targeting.active_boss_main_oi&&oi==targeting.active_boss_main_oi)return p;
          if(is_active_boss_oi(oi)){if(!active_match)active_match=p;break;}
          if(allow_multi){if(!fallback_match)fallback_match=p;break;}
        }
        cur=(gint16)rd16(p,0x16);
      }
    }
    enemy=active_match?active_match:fallback_match;
  }
  return enemy;
}
gpointer choose_target(guint32 oi,guint32 opcode,guint32 thread){
  guint32 offset,enemy,table,from_boss=0,is_boss=0;
  gint32 p1_hp,p2_hp;
  gint64 dx1,dy1,dx2,dy2;
  gpointer repl;
  if(!targeting.enabled||thread!=targeting.thread_id||
     (oi!=122&&oi!=937&&oi!=748)||(opcode!=1&&opcode!=11&&opcode!=25&&opcode!=26))return NULL;
  targeting.queries++;
  if(rd32(targeting.current_rh_address,0)!=targeting.rh||rd32(targeting.rh,0x1c)!=targeting.frame||
     rd32(targeting.rh,0x58)!=targeting.bank)return NULL;
  offset=rd32(targeting.rh,0xe0)-targeting.program;
  table=rd32(targeting.rh,0x1278);
  enemy=find_enemy_in_table((Group *)(guintptr)targeting.groups,targeting.group_count,offset,table,1,0);
  if(!enemy&&targeting.boss_group_count){
    enemy=find_enemy_in_table((Group *)(guintptr)targeting.boss_groups,targeting.boss_group_count,offset,table,0,1);
    if(enemy)from_boss=1;
  }
  if(!enemy&&targeting.extra_group_count){
    enemy=find_enemy_in_table((Group *)(guintptr)targeting.extra_groups,targeting.extra_group_count,offset,table,0,0);
  }
  if(!enemy)return NULL;
  if(!valid(targeting.p1_address,targeting.p1_slot,targeting.p1_generation,122)||
     !valid(targeting.p2_address,targeting.p2_slot,targeting.p2_generation,122)||
     !valid(targeting.visual_address,targeting.visual_slot,targeting.visual_generation,937)||
     !valid(targeting.proxy_address,targeting.proxy_slot,targeting.proxy_generation,748)){
    targeting.stale++;return NULL;
  }
  p1_hp=(gint32)~rd32(targeting.lives,0);
  p2_hp=(gint32)~rd32(targeting.lives,4);
  repl=(gpointer)(guintptr)(oi==122?targeting.p2_address:oi==937?targeting.visual_address:targeting.proxy_address);
  is_boss=from_boss||is_active_boss_oi(rd16(enemy,0x12));
  if(is_boss&&targeting.boss_target_mode!=0){
    if(p2_hp<=0){targeting.boss_routes_p1++;return NULL;}
    if(targeting.boss_target_mode==1){
      if(p1_hp<=0){targeting.boss_routes_p2++;targeting.routes++;return repl;}
      targeting.boss_routes_p1++;return NULL;
    }
    if(targeting.boss_target_mode==2){
      targeting.boss_routes_p2++;targeting.routes++;return repl;
    }
  }
  if(p2_hp<=0)return NULL;
  dx1=(gint64)si32(enemy,0x4c)-si32(targeting.p1_address,0x4c);
  dy1=(gint64)si32(enemy,0x54)-si32(targeting.p1_address,0x54);
  dx2=(gint64)si32(enemy,0x4c)-si32(targeting.p2_address,0x4c);
  dy2=(gint64)si32(enemy,0x54)-si32(targeting.p2_address,0x54);
  if(p1_hp>0&&dx2*dx2+dy2*dy2>=dx1*dx1+dy1*dy1){
    if(is_boss)targeting.boss_routes_p1++;
    return NULL;
  }
  if(is_boss)targeting.boss_routes_p2++;
  targeting.routes++;return repl;
}
void target_enter(GumInvocationContext *ic){
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic,Invocation);guint32 token;
  data->replacement=NULL;
  if(!targeting.enabled||rd32(targeting.current_rh_address,0)!=targeting.rh)return;
  token=rd32(targeting.rh,0x530);
  if(token)data->replacement=choose_target(rd16(token,6),rd16(token,2),gum_invocation_context_get_thread_id(ic));
}
void target_leave(GumInvocationContext *ic){
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic,Invocation);
  if(data->replacement)gum_invocation_context_replace_return_value(ic,data->replacement);
}
