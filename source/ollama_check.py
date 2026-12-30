"""Check local Ollama with a harmless prompt before sharing authorized archive metadata."""
import argparse,json,sys,urllib.request

MODELS=('qwen2.5:7b','qwen2.5:3b')
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def api(path,payload=None):
    if path not in ('/api/tags','/api/ps','/api/generate'):raise ValueError('Unexpected API path')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    req=urllib.request.Request('http://127.0.0.1:11434'+path,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with opener.open(req,timeout=120) as response:return json.loads(response.read(1_000_000))

def check(model):
    if model not in MODELS:raise ValueError('Select a supported local model')
    names={m.get('name') or m.get('model') for m in api('/api/tags').get('models',[])}
    if model not in names:raise ValueError('Model not installed. Run ollama pull '+model)
    result=api('/api/generate',{'model':model,'prompt':'Return only JSON: {"ready":true}. No other text.','format':'json','stream':False,'options':{'temperature':0,'num_predict':40},'keep_alive':'5m'})
    if json.loads(result['response']).get('ready') is not True:raise ValueError('Model did not return expected structured JSON')
    active=next((m for m in api('/api/ps').get('models',[]) if (m.get('name') or m.get('model'))==model),{})
    print('Local API responded; structured JSON probe passed. No archive data was submitted.')
    total=active.get('size',0); vram=active.get('size_vram',0)
    if total:print(f'Reported allocation: {vram/1e9:.2f} GB GPU / {total/1e9:.2f} GB total ({100*vram/total:.1f}% GPU). Verify with ollama ps.')
    else:print('Model allocation unavailable; run ollama ps.')
    print('Important: verify the Ollama server log confirms cloud is disabled. Loopback alone is not proof of local-only inference.')
    return active
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--model',choices=MODELS,default=MODELS[0]);args=p.parse_args()
    try:check(args.model)
    except (OSError,ValueError,KeyError,TypeError) as e:print('Check failed:',e,file=sys.stderr);sys.exit(1)
