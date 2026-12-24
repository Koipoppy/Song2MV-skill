"""Generate the movable, offline review companion beside the numbered MP4."""
import base64
import hashlib
import io
import json
from pathlib import Path
from urllib.parse import quote

import av


def _thumbnail(movie, stream, shot, fps):
    # Seek from a preceding keyframe. Exclude any final black hold from the sample.
    start = shot["start_frame"]
    frame = start + shot.get("source_frames", shot["frames"]) // 2
    origin = stream.start_time or 0
    pts = origin + round(frame / (stream.time_base * fps))
    movie.seek(pts, stream=stream)
    for image in movie.decode(video=0):
        number = round((image.pts - origin) * stream.time_base * fps)
        if number < frame:
            continue
        if number != frame:
            break
        thumb = image.to_image()
        thumb.thumbnail((480, 300))
        buf = io.BytesIO()
        thumb.save(buf, "JPEG", quality=84)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    raise ValueError(f"无法提取镜头 {shot['id']} 的第 {frame} 帧")


def build_review(plan, video: Path, target: Path):
    """Embed only display metadata and previews; never expose local source paths."""
    video, target = Path(video).resolve(), Path(target).resolve()
    if video.parent != target.parent or video == target:
        raise ValueError("请将审片页放在编号视频旁，使用不同的文件名")
    shots, fps = [], plan["fps"]
    with av.open(str(video)) as movie:
        stream = movie.streams.video[0]
        stream.codec_context.thread_count = 4
        for shot in plan["shots"]:
            take = Path(shot["take"]).resolve()
            link = ""
            if take.is_relative_to(target.parent) and take.suffix.lower() in (".mp4", ".mov", ".webm") and take.is_file():
                link = quote(take.relative_to(target.parent).as_posix())
            shots.append(dict(id=shot["id"], a=shot["start_frame"], b=shot["end_frame"],
                              desc=shot["description"], take=link, src=shot["in_frame"],
                              count=shot.get("source_frames", shot["frames"]),
                              img=_thumbnail(movie, stream, shot, fps)))
            if shot.get("dissolve_frames"):
                shots[-1]["mix"] = shot["dissolve_frames"]
    data = dict(title=plan["title"], fps=fps, video=quote(video.name), shots=shots)
    # A retake can have identical cut times. Keep its notes separate on the same origin.
    identity = hashlib.sha256(json.dumps(data, sort_keys=True).encode())
    with video.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            identity.update(chunk)
    data["key"] = "song2mv-" + identity.hexdigest()[:24]
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    target.write_text(PAGE.replace("@DATA@", payload), encoding="utf-8")
    return target


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>逐镜审片</title>
<style>
:root{--bg:#15191b;--soft:#a5b5b8;--rule:#364144;--ink:#f5f2e9;--gold:#ffca76;color-scheme:dark}
*{box-sizing:border-box}
body{max-width:1600px;margin:auto;padding:22px 3vw;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,sans-serif;overflow-wrap:anywhere}
button,textarea{font:inherit;color:inherit;background:#202729;border:1px solid var(--rule);border-radius:6px}
button{cursor:pointer;padding:6px 12px;white-space:nowrap;font-size:14px}
button:hover,a,b{color:var(--gold)}button:disabled{opacity:.42;cursor:auto}
:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
input{accent-color:var(--gold);cursor:pointer}
h1{font:600 clamp(22px,3vw,36px)/1.4 Georgia,"Songti SC",SimSun,serif;margin:0;letter-spacing:.04em}
small,time,#save{color:var(--soft);font-size:13px}
time{font-family:Consolas,monospace;white-space:nowrap}
header,.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.spread,header{justify-content:space-between}
header{border-bottom:1px solid var(--rule);padding-bottom:16px}
header small{letter-spacing:.12em}
#export{background:var(--gold);color:#231e16;font-weight:650;padding:8px 16px}
main{display:grid;grid-template-columns:minmax(0,1fr) minmax(320px,27%);gap:28px;margin-top:22px}
video,#still{width:100%;max-height:57vh;background:black;object-fit:contain;border-radius:6px;vertical-align:top}
video{cursor:pointer}video:fullscreen{max-height:none}
#controls{margin:14px 0}.seek{flex-wrap:nowrap}
#mixes:not(:empty){margin-top:10px}
#range{flex:1;min-width:0}#clock{font-size:16px;color:var(--ink)}
.seek+div{margin-top:10px}#loop{vertical-align:middle}
#editor{margin-top:16px;padding-top:14px;border-top:1px solid var(--rule)}
#active{font-size:19px}#desc{margin:4px 0 12px;white-space:pre-line}
textarea{width:100%;resize:vertical;min-height:94px;padding:10px 14px;margin-top:8px}
#rail{max-height:calc(100vh - 164px);overflow:auto;margin-top:8px;scrollbar-width:thin}
.card{display:grid;grid-template-columns:39% minmax(0,1fr);gap:12px;align-items:center;width:100%;text-align:left;
  border:0;border-top:1px solid var(--rule);background:none;padding:12px 8px;border-radius:0}
.card[aria-current=true]{background:#303334;box-shadow:inset 3px 0 var(--gold)}
.card img{width:100%;aspect-ratio:2;object-fit:contain;background:black}
.card span{min-width:0}.card strong,.card em{display:block;overflow:hidden;text-overflow:ellipsis}
.card strong{font-weight:500}.card em{color:var(--gold);font-style:normal;font-size:12px}
@media(max-width:900px){
  body{padding:14px}main{grid-template-columns:minmax(0,1fr);gap:16px;margin-top:16px}
  #rail{max-height:55vh}.card{grid-template-columns:118px minmax(0,1fr)}
  button{padding:7px 9px}textarea{font-size:16px}.row{gap:7px}#clock{font-size:14px}
}
</style>
<header>
 <div><small id="meta"></small><h1 id="title"></h1></div>
 <div class="row"><span id="save" role="status"></span><button id="export">下载意见</button></div>
</header>
<main>
 <section>
  <video id="film" playsinline preload="auto" aria-label="编号审片视频"></video>
  <img id="still" alt="本镜预览" hidden>
  <p id="warning" hidden>视频无法播放，仍可看缩略图和填写意见。请将编号视频与本页放在一起。</p>
  <div id="controls">
   <div class="row seek"><button id="play">播放</button><time id="clock"></time>
    <input id="range" type="range" min="0" step="1" value="0" aria-label="定位到帧">
    <button id="mute">静音</button><button id="full">全屏</button></div>
   <div class="row spread">
    <div class="row"><button id="back">上一镜</button><button id="again">重播</button><button id="next">下一镜</button>
     <label><input type="checkbox" id="loop"> 循环本镜</label></div>
    <div class="row"><button id="prev">上一帧</button><button id="step">下一帧</button></div>
   </div>
   <div class="row" id="mixes"></div>
  </div>
  <div id="editor">
   <div class="row spread"><b id="active"></b><time id="span"></time></div>
   <p id="desc"></p>
   <div class="row spread"><small id="trim"></small><a id="take" target="_blank" rel="noopener" hidden>查看无字选段 ↗</a></div>
   <div class="row spread"><label for="note">本镜意见</label><button id="mark">插入时码</button></div>
   <textarea id="note" rows="3" placeholder="写下需要修改的画面或动作"></textarea>
   <small>批注仅保存在当前浏览器。换设备或移动文件前，请先下载意见。</small>
  </div>
 </section>
 <aside><div class="row spread"><strong>分镜索引</strong><small id="count"></small></div><nav id="rail"></nav></aside>
</main>
<script>
'use strict';
const {title,fps,video,shots,key}=@DATA@;
const $=id=>document.getElementById(id),v=$('film'),note=$('note'),rail=$('rail'),cards=[];
const last=shots[shots.length-1].b-1;
const stamp=f=>{
 const ms=Math.round(f*1000/fps),pad=(n,d=2)=>String(n).padStart(d,'0');
 return pad(Math.floor(ms/60000))+':'+pad(Math.floor(ms/1000)%60)+'.'+pad(ms%1000,3);
};
const span=s=>stamp(s.a)+' – '+stamp(s.b);
let active=-1,frame=0,offline=false,notes=new Map(),raf;
document.title=title+' · 逐镜审片';
$('title').textContent=title;
$('meta').textContent='逐镜审片　/　'+fps+' FPS　/　'+stamp(last+1);
$('range').max=last;
try{
 const saved=JSON.parse(localStorage.getItem(key)||'[]');
 for(const [id,text] of saved)if(typeof text==='string')notes.set(id,text);
}catch{$('save').textContent='无法读取本地批注'}
function count(){
 const n=shots.filter(s=>notes.get(s.id)?.trim()).length;
 $('count').textContent=shots.length+' 镜　·　'+n+' 条批注';
 $('export').disabled=!n;
}
function select(i){
 if(active===i)return;
 if(active>=0)cards[active].removeAttribute('aria-current');
 active=i;
 const s=shots[i],card=cards[i];
 card.setAttribute('aria-current','true');
 const r=card.getBoundingClientRect(),box=rail.getBoundingClientRect();
 if(r.top<box.top||r.bottom>box.bottom)rail.scrollTop+=r.top-box.top-box.height*.3;
 $('active').textContent='镜头 '+s.id;
 $('span').textContent=span(s);
 $('desc').textContent=s.desc;
 $('trim').textContent='原片第 '+s.src+'–'+(s.src+s.count-1)+' 帧（从 0 计）';
 $('take').hidden=!s.take;
 if(s.take)$('take').href=s.take;
 $('still').src=s.img;
 $('back').disabled=i===0;$('next').disabled=i===shots.length-1;
 note.value=notes.get(s.id)||'';
}
function display(f){
 frame=Math.max(0,Math.min(f,last));
 $('range').value=frame;$('clock').textContent=stamp(frame);
 $('prev').disabled=frame===0;$('step').disabled=frame===last;
 if(frame<shots[active].a||frame>=shots[active].b)select(shots.findIndex(s=>s.b>frame));
}
function seek(f){
 display(f);
 if(!offline)v.currentTime=(frame+.1)/fps;
}
function play(){v.play().catch(()=>{if(v.error)unavailable()})}
function jump(i){select(i);seek(shots[i].a);if(!offline)play()}
function sync(){
 if(offline||v.seeking)return;
 const f=Math.floor(v.currentTime*fps+.0001);
 if(!v.paused&&$('loop').checked&&f>=shots[active].b)seek(shots[active].a);
 else display(f);
}
function tick(){sync();if(!v.paused)raf=requestAnimationFrame(tick)}
function unavailable(){
 offline=true;$('controls').hidden=v.hidden=$('mark').hidden=true;
 $('still').hidden=$('warning').hidden=false;
}
shots.forEach((s,i)=>{
 if(s.mix){
  const jumpMix=document.createElement('button');
  jumpMix.textContent='叠化 '+shots[i-1].id+' → '+s.id+' · '+s.mix+' 帧';
  jumpMix.onclick=()=>{
   $('loop').checked=false;
   seek(s.a-Math.max(3*fps,Math.floor(s.mix/2)));
   if(!offline)play();
  };
  $('mixes').appendChild(jumpMix);
 }
 const b=document.createElement('button');b.className='card';
 b.innerHTML='<img alt=""><span><time></time><strong></strong><em></em></span>';
 b.querySelector('img').src=s.img;b.querySelector('time').textContent=stamp(s.a);
 b.querySelector('strong').textContent=s.id+'　'+s.desc;
 b.querySelector('em').textContent=notes.get(s.id)||'';
 b.onclick=()=>{jump(i);if(matchMedia('(max-width:900px)').matches)$('film').parentNode.scrollIntoView()};
 cards.push(b);rail.appendChild(b);
});
select(0);display(0);count();
v.onerror=unavailable;
v.onplay=()=>{note.blur();$('play').textContent='暂停';cancelAnimationFrame(raf);tick()};
v.onpause=()=>{cancelAnimationFrame(raf);$('play').textContent='播放';sync()};
v.onseeked=sync;
v.onended=()=>{if($('loop').checked)jump(active)};
v.onclick=$('play').onclick=()=>v.paused?play():v.pause();
$('range').oninput=e=>seek(+e.target.value);
$('mute').onclick=()=>{v.muted=!v.muted;$('mute').textContent=v.muted?'开声':'静音'};
$('full').hidden=!document.fullscreenEnabled;
$('full').onclick=()=>v.requestFullscreen();
$('back').onclick=()=>jump(active-1);$('next').onclick=()=>jump(active+1);
$('again').onclick=()=>jump(active);
$('prev').onclick=()=>{v.pause();seek(frame-1)};
$('step').onclick=()=>{v.pause();seek(frame+1)};
$('take').onclick=note.onfocus=()=>v.pause();
note.oninput=()=>{
 notes.set(shots[active].id,note.value);count();
 cards[active].querySelector('em').textContent=note.value;
 try{localStorage.setItem(key,JSON.stringify([...notes]));$('save').textContent='已保存在本机'}
 catch{$('save').textContent='自动保存不可用，请下载意见'}
};
$('mark').onclick=()=>{
 v.pause();sync();note.focus();
 note.setRangeText('['+stamp(frame)+'] ',note.selectionStart,note.selectionEnd,'end');note.oninput();
};
$('export').onclick=()=>{
 const body=shots.filter(s=>notes.get(s.id)?.trim()).map(s=>'镜头 '+s.id+'　'+span(s)+'\r\n'+notes.get(s.id).trim());
 const link=document.createElement('a');
 link.download='逐镜意见.txt';
 link.href=URL.createObjectURL(new Blob(['\ufeff'+title+'\r\n\r\n'+body.join('\r\n\r\n')],{type:'text/plain;charset=utf-8'}));
 link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
};
v.src=video;
</script></html>"""
