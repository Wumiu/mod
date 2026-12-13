#include <gum/guminterceptor.h>
typedef struct {
  guint32 enabled,rh,frame,current_rh_address,program,condition_count,conditions;
  guint32 body,slot,generation,checks,alternate,depth,thread_id;
  guint32 peer_cam_valid;
  gint32 peer_cam_x,peer_cam_y;
} Interest;
typedef struct { guint32 changed,rh;gint32 x,y; } Invocation;
extern Interest interest;
static guint32 rd32(guint32 p,guint32 n){return *(guint32 *)(guintptr)(p+n);}
static guint16 rd16(guint32 p,guint32 n){return *(guint16 *)(guintptr)(p+n);}
static gint32 si32(guint32 p,guint32 n){return *(gint32 *)(guintptr)(p+n);}
static gint64 min(gint64 a,gint64 b){return a<b?a:b;}
static gint32 clamp(gint32 n,gint32 maximum){return n<0?0:n>maximum?maximum:n;}
static gint64 clearance(guint32 object,gint32 x,gint32 y,gint32 w,gint32 h){
  gint64 left=(gint64)si32(object,0x4c)-si32(object,0x58),top=(gint64)si32(object,0x54)-si32(object,0x5c);
  return min(min(left-x,(gint64)x+w-left-si32(object,0x60)),min(top-y,(gint64)y+h-top-si32(object,0x64)));
}
guint32 interest_size(void){return sizeof(Interest);}
guint32 interest_choice(guint32 object,gint32 *out){
  guint32 table=rd32(interest.rh,0x1278),body=interest.body;
  gint32 w=si32(interest.rh,0x19c),h=si32(interest.rh,0x1a0),mw=si32(interest.rh,0xa8),mh=si32(interest.rh,0xac),x,y;
  if(!interest.enabled||rd32(interest.current_rh_address,0)!=interest.rh||rd32(interest.rh,0x1c)!=interest.frame||
    interest.slot>=rd32(interest.rh,0x40)||rd32(table,interest.slot*8)!=body||rd16(body,0x1a)!=interest.generation||
    rd32(body,8)!=interest.rh||(rd16(body,0x7c)&1)||w<96||h<96||w>8192||h>8192||mw<w||mh<h)return 0;
  if(interest.peer_cam_valid){
    x=clamp(interest.peer_cam_x,mw-w);y=clamp(interest.peer_cam_y,mh-h);
  }else{
    x=clamp(si32(body,0x4c)-w/2,mw-w);y=clamp(si32(body,0x54)-45-h/2,mh-h);
  }
  if(clearance(object,x,y,w,h)<=clearance(object,si32(interest.rh,0xb0),si32(interest.rh,0xb4),w,h))return 0;
  out[0]=x;out[1]=y;return 1;
}
void interest_enter(GumInvocationContext *ic){
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic,Invocation);guint32 event,object,offset,low=0,high,table,slot;
  gint32 origin[2];data->changed=0;
  if(!interest.enabled||gum_invocation_context_get_thread_id(ic)!=interest.thread_id)return;
  event=rd32(ic->cpu_context->esp,4);object=rd32(ic->cpu_context->esp,8);
  offset=event-interest.program;high=interest.condition_count;
  while(low<high){guint32 middle=(low+high)/2;if(rd32(interest.conditions,middle*4)<offset)low=middle+1;else high=middle;}
  if(low>=interest.condition_count||rd32(interest.conditions,low*4)!=offset)return;
  if(!object||rd32(interest.current_rh_address,0)!=interest.rh||rd32(object,8)!=interest.rh)return;
  slot=rd16(object,0);table=rd32(interest.rh,0x1278);
  if(slot>=rd32(interest.rh,0x40)||rd32(table,slot*8)!=object||(rd16(object,0x7c)&1))return;
  interest.checks++;
  if(!interest_choice(object,origin))return;
  data->changed=1;data->rh=interest.rh;data->x=si32(interest.rh,0xb0);data->y=si32(interest.rh,0xb4);
  *(gint32 *)(guintptr)(interest.rh+0xb0)=origin[0];*(gint32 *)(guintptr)(interest.rh+0xb4)=origin[1];
  interest.depth++;interest.alternate++;
}
void interest_leave(GumInvocationContext *ic){
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic,Invocation);
  if(data->changed){
    *(gint32 *)(guintptr)(data->rh+0xb0)=data->x;*(gint32 *)(guintptr)(data->rh+0xb4)=data->y;
    interest.depth--;
  }
}
