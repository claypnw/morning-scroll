import {VOICES} from './voices.mjs';
import {ParadeeG2P} from './paradee-g2p.js';
import {MisakiEnglish,englishFallback} from './misaki-en.js';
import {loadTokenizer,tokenize} from './tokenizer.mjs';
const root=new URL('./',import.meta.url);
const runtimeDir='vendor/ort-1.23.2-6eac26613cd7a0c3116bdaaeff600bc26cb4cef070972ab46949c03cca47f225/';
const hashes={'vendor/ort-1.23.2-6eac26613cd7a0c3116bdaaeff600bc26cb4cef070972ab46949c03cca47f225/ort.wasm.min.mjs':'69751720f611e37d1ce2fa3c6ebaa80f949014752636c5f8887a63d40feadcc7','vendor/ort-1.23.2-6eac26613cd7a0c3116bdaaeff600bc26cb4cef070972ab46949c03cca47f225/ort-wasm-simd-threaded.mjs':'90a557d15c02bac4504d95b67f431d8594635ed2a0a62a7f2cd83d090ff91d3e','vendor/ort-1.23.2-6eac26613cd7a0c3116bdaaeff600bc26cb4cef070972ab46949c03cca47f225/ort-wasm-simd-threaded.wasm':'45eaee27761ad883742a8d4b8fce1538d60ce43b51adf1726fafccc59b8c1a15','hugh.onnx':'36db3b18dcdfe1e5bf7e0bd4828a0d2e7cd80556e2b8cdd03ca3026434457232','g2p/g2p.onnx':'121609f7860de960e329b882695b46b208232af0b05f8a00918dbd91bc3c5be8','tokenizer.json':'77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34','g2p/g2p.json':'86694d99fb88dbd915d9ffd28b34f3d1d1945f50ee54f4ba87ef9b41d7a2a18b','g2p/en-tags.json':'432cfa885919edba6af613a83596db5ae305519e33fa70b36886967ed08aa31a','misaki/us_gold.json':'dc414872a49a28ae6c141463d502fd945f3b2fde040484fdc47d00cc4612686f','misaki/us_silver.json':'de8f67be911bb6c659187b4a65fd966b6a30e56350e0f790d763210b053ac475'};
async function loadFile(path,json=false){let hash=hashes[path];if(!hash&&path.endsWith('.onnx')){const v=path.slice(0,-5);if(Object.hasOwn(VOICES,v))hash=VOICES[v].hash;}if(!hash)throw Error('Unknown asset');const url=new URL(path,root);if(url.origin!==self.location.origin)throw Error('Asset origin mismatch');const r=await fetch(url,{credentials:'omit',redirect:'error'});if(!r.ok||r.redirected||r.url!==url.href)throw Error(path+' HTTP '+r.status+' or unexpected response URL');const bytes=await r.arrayBuffer();const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),n=>n.toString(16).padStart(2,'0')).join('');if(digest!==hash)throw Error('Voice asset integrity check failed: '+path);return json?JSON.parse(new TextDecoder().decode(bytes)):new Uint8Array(bytes)}
// Worker module imports lack an integrity parameter. The JS preflight catches
// stable corruption; immutable deployment paths + independently verified live
// bytes are mandatory because dynamic import still loads JS by URL. Never
// switch to blob:, data:, eval or weaker CSP to execute verified JS bytes.
let runtimePromise,frontendPromise,voiceSession,loadedVoice='',busy=false;
async function loadRuntime(){
 const core=runtimeDir+'ort.wasm.min.mjs',glue=runtimeDir+'ort-wasm-simd-threaded.mjs',wasm=runtimeDir+'ort-wasm-simd-threaded.wasm';
 const [, , wasmBytes]=await Promise.all([loadFile(core),loadFile(glue),loadFile(wasm)]);
 const ort=await import(new URL(core,root).href);
 // Use the checked bytes directly, so the WASM runtime cannot re-fetch
 // the binary by URL. Both JavaScript module URLs remain immutable and local.
 ort.env.wasm.numThreads=1;
 ort.env.wasm.proxy=false;
 ort.env.wasm.wasmPaths={mjs:new URL(glue,root).href};
 ort.env.wasm.wasmBinary=wasmBytes;
 return ort;
}
async function loadFrontend(ort){
 const [gmodel,gdata,tags,gold,silver,tok]=await Promise.all([loadFile('g2p/g2p.onnx'),loadFile('g2p/g2p.json',true),loadFile('g2p/en-tags.json',true),loadFile('misaki/us_gold.json',true),loadFile('misaki/us_silver.json',true),loadFile('tokenizer.json',true)]);
 const own=await ParadeeG2P.create(ort,gmodel,gdata),plain=new MisakiEnglish(false,{gold,silver},tags);
 await loadTokenizer(tok);return {g2p:new MisakiEnglish(false,{gold,silver},tags,englishFallback(own,false,plain)),vocab:tok.model.vocab};
}
function splitText(t){return t.replace(/\u00a0/g,' ').trim().split(/(?<=[.!?…])\s+|\n+/u).filter(Boolean);}
function chunks(ps,vocab){let a=[...ps].filter(c=>c!=='$'&&Object.hasOwn(vocab,c));let out=[];while(a.length){let n=Math.min(510,a.length);if(a.length>510){const j=a.slice(0,510).lastIndexOf(' ');if(j>0)n=j+1;}out.push([0,...a.splice(0,n).map(c=>vocab[c]),0]);}return out;}
self.onmessage=async({data:d})=>{if(!d||d.type!=='read'||busy)return;const id=d.id;busy=true;try{
 if(typeof d.text!=='string'||!d.text.trim()||d.text.length>12000)throw Error('Story must contain 1–12,000 characters.');
 self.postMessage({id,type:'status',message:'Loading verified '+(VOICES[d.voice]?.name||'voice')+' files…'});
 if(!Object.hasOwn(VOICES,d.voice))throw Error('Unknown narrator');
 const voice=VOICES[d.voice];
 // Optional age-feel speed from the character mapping (voices.mjs). The
 // model graph takes a speed input; absent or invalid values read at 1.
 const speed=(typeof d.speed==='number'&&Number.isFinite(d.speed))?Math.min(1.1,Math.max(0.85,d.speed)):1;
 const ort=await (runtimePromise??=loadRuntime());
 const front=frontendPromise??=loadFrontend(ort);
 if(loadedVoice!==d.voice||!voiceSession){if(voiceSession){await voiceSession.release();voiceSession=null;}loadedVoice='';const model=await loadFile(d.voice+'.onnx');voiceSession=await ort.InferenceSession.create(model,{executionProviders:['wasm']});loadedVoice=d.voice;}
 const {g2p,vocab}=await front;const session=voiceSession;
 let sentences=splitText(d.text),count=0;
 for(let i=0;i<sentences.length;i++){const ps=await g2p.phonemize(sentences[i]);for(const p of chunks(ps,vocab)){
 let out=await session.run({input_ids:new ort.Tensor('int64',BigInt64Array.from(p,BigInt),[1,p.length]),speed:new ort.Tensor('float32',Float32Array.of(speed),[1])});
 let wave=Float32Array.from(out.waveform.data);
 if(!wave.length||wave.length>24000*120||!wave.every(Number.isFinite))throw Error('Invalid or excessive audio output.');
 count+=wave.length;if(count>24000*1800)throw Error('Story audio exceeded 30 minutes.');
 const gain=10**(voice.gain/20);for(let k=0;k<wave.length;k++){const x=wave[k]*gain,a=Math.abs(x);wave[k]=a<.9?x:Math.sign(x)*(.9+.1*Math.tanh((a-.9)/.1));}
 self.postMessage({id,type:'chunk',wave,index:i+1,total:sentences.length},[wave.buffer]);
 }}
 self.postMessage({id,type:'done',count});
 }catch(e){runtimePromise=undefined;frontendPromise=undefined;voiceSession=null;loadedVoice='';self.postMessage({id,type:'error',message:String(e?.message||e)})}finally{busy=false}};
