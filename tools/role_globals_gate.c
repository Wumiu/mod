#include <gum/guminterceptor.h>
typedef struct { guint32 index,address; } Binding;
typedef struct { guint32 enabled,count,bindings,application,routes; } RoleGlobals;
typedef struct { gpointer replacement; } Invocation;
extern RoleGlobals role_globals;
extern gpointer actor_lookup(guint32 oi,guint32 thread);
void globals_enter(GumInvocationContext *ic){
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic,Invocation);Binding *bindings;guint32 i,index;
  data->replacement=NULL;
  if(!role_globals.enabled||role_globals.count>32||ic->cpu_context->ecx!=role_globals.application)return;
  index=ic->cpu_context->edx;bindings=(Binding *)(guintptr)role_globals.bindings;
  for(i=0;i<role_globals.count;i++)if(bindings[i].index==index){
    guint32 tag=*(guint32 *)(guintptr)bindings[i].address;
    if((tag==0||tag==2)&&actor_lookup(122,gum_invocation_context_get_thread_id(ic))!=NULL)
      data->replacement=(gpointer)(guintptr)bindings[i].address;
    return;
  }
}
void globals_leave(GumInvocationContext *ic){
  Invocation *data=GUM_IC_GET_INVOCATION_DATA(ic,Invocation);
  if(data->replacement!=NULL){gum_invocation_context_replace_return_value(ic,data->replacement);role_globals.routes++;}
}
guint32 role_globals_size(void){return sizeof(RoleGlobals);}
