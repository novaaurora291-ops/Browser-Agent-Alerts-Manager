# exec'd by ext_upgrade_e2e.py --probe (globals: tab, B, pump, check, OUT, json, os): attach a 3:12 16 kHz WAV
# (~6.1 MB) to profile B's composer through Hark's own file input and watch the chip / upload / Send button for 90 s.
# NOTHING is sent: the chip is removed at the end.
PROBE_JS = r"""(async()=>{
const secs=192, rate=16000, n=secs*rate, buf=new ArrayBuffer(44+n*2), dv=new DataView(buf);
const w=(o,s)=>{for(let i=0;i<s.length;i++) dv.setUint8(o+i,s.charCodeAt(i));};
w(0,'RIFF'); dv.setUint32(4,36+n*2,true); w(8,'WAVE'); w(12,'fmt '); dv.setUint32(16,16,true); dv.setUint16(20,1,true); dv.setUint16(22,1,true);
dv.setUint32(24,rate,true); dv.setUint32(28,rate*2,true); dv.setUint16(32,2,true); dv.setUint16(34,16,true); w(36,'data'); dv.setUint32(40,n*2,true);
for(let i=0;i<n;i++) dv.setInt16(44+i*2, Math.round(3000*Math.sin(i/7)*Math.sin(i/16000)), true);
const name='probe-'+Date.now()+'.wav';
const ed=document.querySelector('textarea[data-testid=chat-input]'); const pill=ed.closest('[data-composer-pill]');
const inp=pill.querySelector('input[type=file]')||document.querySelector('input[type=file]');
window.__probe={name, t0:performance.now(), log:[], resBefore:performance.getEntriesByType('resource').length};
const po=new PerformanceObserver(l=>{for(const e of l.getEntries()) if(e.startTime>=window.__probe.t0-5) window.__probe.log.push({k:'res', n:e.name.replace(/\?.*/,'').slice(-90), it:e.initiatorType, st:Math.round(e.startTime-window.__probe.t0), end:Math.round(e.responseEnd-window.__probe.t0), status:e.responseStatus, size:e.transferSize});});
po.observe({type:'resource', buffered:false}); window.__probePO=po;
const dt=new DataTransfer(); dt.items.add(new File([buf],name,{type:'audio/wav'})); inp.files=dt.files; inp.dispatchEvent(new Event('change',{bubbles:true}));
return {name, bytes:buf.byteLength, resBefore:window.__probe.resBefore, inputAccept:inp.accept};})()"""
SNAP_JS = r"""(()=>{const p=window.__probe; const name=p.name;
const chip=[...document.querySelectorAll('[aria-label]')].find(x=>x.getAttribute('aria-label')==='Open preview for '+name);
const car=chip&&chip.closest('[data-testid=carousel]');
const ed=document.querySelector('textarea[data-testid=chat-input]'); const pill=ed.closest('[data-composer-pill]');
const btns=[...pill.querySelectorAll('button')].map(b=>({l:b.getAttribute('aria-label')||b.textContent.trim().slice(0,20), dis:b.disabled, ad:b.getAttribute('aria-disabled'), tid:b.getAttribute('data-testid')||''}));
const strip=s=>s.replace(/<path[^>]*>/g,'').replace(/<svg.*?<\/svg>/gs,'<svg/>');
return {t:Math.round(performance.now()-p.t0), chip:!!chip, chipHtml:car?strip(car.outerHTML).slice(0,1500):'', busy:car?[...car.querySelectorAll('[aria-busy=true],[role=progressbar],[data-uploading],[data-state],progress')].map(e=>e.tagName+':'+(e.getAttribute('data-state')||e.getAttribute('aria-valuenow')||'')).slice(0,6):[],
 btns, resLen:performance.getEntriesByType('resource').length, log:p.log.slice()};})()"""
try:
    for _i in range(60):
        if tab[B].ev("!!document.querySelector('textarea[data-testid=chat-input]')"):
            break
        pump(1); tab[B].open()
    pump(2)
    r0 = tab[B].ev(PROBE_JS)
    snaps = []
    for i in range(60):
        pump(1.5)
        s = tab[B].ev(SNAP_JS)
        snaps.append(s)
        if i == 2:
            tab[B].shot("probe_uploading.png")
    json.dump({"start": r0, "snaps": snaps}, open(os.path.join(OUT, "upload_probe.json"), "w"), indent=1)
    tab[B].shot("probe_end.png")
    rm = tab[B].ev("(()=>{const n=window.__probe.name; const b=[...document.querySelectorAll('button[aria-label]')].find(x=>x.getAttribute('aria-label')==='Remove '+n); if(b) b.click(); try{window.__probePO.disconnect()}catch(e){} return !!b})()")
    pump(1.5)
    left = tab[B].ev("(()=>!![...document.querySelectorAll('[aria-label]')].find(x=>x.getAttribute('aria-label')==='Open preview for '+window.__probe.name))()")
    check("probe: long WAV attached, Hark upload observed for 90 s, chip removed (nothing sent)", rm and not left, {"start": r0, "last": {k: snaps[-1].get(k) for k in ("t", "chip", "busy", "btns", "resLen")}})
except Exception as e:
    import traceback
    check("probe ran", False, traceback.format_exc()[-800:])
