"""Local-only Ollama transport: fixed loopback URL, explicit model, no cloud fallback."""
import json
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from researcher import Cancelled, research, MAX_OUTPUT_TOKENS

LOCAL_MODEL='qwen3:8b'
LOCAL_INPUT_BYTES=8000
BASE='http://127.0.0.1:11434'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def local_open(request,timeout):
    # Avoid machine-wide proxies and redirects: submitted data stays on loopback.
    return build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=timeout)

def local_status():
    try:
        with local_open(BASE+'/api/tags',timeout=3) as response:
            models=json.load(response).get('models',[])
        found=next((m for m in models if m.get('name')==LOCAL_MODEL),None)
        if not found or found.get('size',0)<1000000:
            return False,'Open PowerShell and run: ollama run qwen3:8b'
        request=Request(BASE+'/api/show',data=json.dumps({'model':LOCAL_MODEL}).encode(),headers={'Content-Type':'application/json'})
        with local_open(request,timeout=3) as response:info=json.load(response)
        if info.get('remote_host') or info.get('remote_model'):
            return False,'Cloud-backed model rejected. Use the downloaded local qwen3:8b model.'
        return True,'Local Qwen3 8B is installed. No API key or paid API calls.'
    except (OSError,ValueError,URLError,HTTPError):
        return False,'Open the Ollama app, then refresh this dashboard.'

def convert_messages(payload):
    messages=[{'role':'system','content':payload['system']}]
    names={}
    for item in payload['messages']:
        content=item['content']
        if isinstance(content,str):messages.append({'role':item['role'],'content':content});continue
        if item['role']=='assistant':
            text=''.join(b.get('text','') for b in content if b['type']=='text')
            tools=[]
            for b in content:
                if b['type']=='tool_use':
                    names[b['id']]=b['name']
                    tools.append({'function':{'name':b['name'],'arguments':b['input']}})
            msg={'role':'assistant','content':text}
            if tools:msg['tool_calls']=tools
            messages.append(msg)
        else:
            for b in content:
                if b['type']=='tool_result':
                    messages.append({'role':'tool','tool_name':names.get(b['tool_use_id'],''),'content':b['content']})
                elif b['type']=='text':messages.append({'role':'user','content':b['text']})
    return messages

def ollama_stream(key,payload,cancel,emit):
    tools=[{'type':'function','function':{'name':t['name'],'description':t['description'],'parameters':t['input_schema']}} for t in payload['tools']]
    body={'model':LOCAL_MODEL,'messages':convert_messages(payload),'tools':tools,'stream':True,'think':False,
          'keep_alive':'5m','options':{'num_ctx':16384,'num_predict':min(payload.get('max_tokens',MAX_OUTPUT_TOKENS),MAX_OUTPUT_TOKENS),'temperature':0}}
    if 'format' in payload:body['format']=payload['format']
    encoded=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode()
    if len(encoded)>12000:
        raise RuntimeError('Local context budget reached. Use a smaller prompt/file sample; no input was silently truncated.')
    request=Request(BASE+'/api/chat',data=encoded,headers={'Content-Type':'application/json'})
    text='';tool_calls=[];done=False;usage={};reason=None
    try:
        with local_open(request,timeout=180) as response:
            for raw in response:
                if cancel.is_set():raise Cancelled()
                if not raw.strip():continue
                event=json.loads(raw)
                if event.get('error'):raise RuntimeError('Ollama reported a generation error. No handoff completed.')
                msg=event.get('message',{})
                delta=msg.get('content','')
                if delta:text+=delta;emit('text',delta)
                # Intentionally ignore any thinking field, even if an older server emits it.
                for call in msg.get('tool_calls',[]):
                    fn=call.get('function',{})
                    args=fn.get('arguments',{})
                    if isinstance(args,str):args=json.loads(args)
                    if not isinstance(args,dict):raise RuntimeError('Local model returned invalid tool arguments.')
                    tool_calls.append({'type':'tool_use','id':'local_'+str(len(tool_calls)),
                                       'name':fn.get('name',''),'input':args})
                if event.get('done'):
                    done=True;reason=event.get('done_reason','stop')
                    usage={'input_tokens':event.get('prompt_eval_count',0),'output_tokens':event.get('eval_count',0)}
    except HTTPError as exc:
        raise RuntimeError('Ollama request failed (HTTP '+str(exc.code)+'). Check that qwen3:8b is installed; no paid fallback was used.') from None
    except (OSError,TimeoutError,URLError):
        raise RuntimeError('Local Ollama connection failed or timed out. Open Ollama and try a smaller sample. No paid fallback was used.') from None
    if not done:raise RuntimeError('Local stream ended early. The handoff is incomplete.')
    blocks=([{'type':'text','text':text}] if text else [])+tool_calls
    stop='max_tokens' if reason=='length' else 'tool_use' if tool_calls else 'end_turn' if reason=='stop' else 'incomplete'
    return blocks,stop,usage,LOCAL_MODEL

def local_research(key,prompt,files,cancel,emit):
    if len(prompt.encode())+sum(len(v.encode()) for v in files.values())>LOCAL_INPUT_BYTES:
        raise RuntimeError('For the local Researcher, keep prompt and file text below 8 KB combined. Start with a small CSV sample.')
    return research('',prompt,files,cancel,emit,transport=ollama_stream,model=LOCAL_MODEL,provider='Local Qwen3')
