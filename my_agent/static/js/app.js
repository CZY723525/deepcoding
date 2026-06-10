document.addEventListener('DOMContentLoaded',()=>{
    const $=id=>document.getElementById(id);
    const fileTree=$('file-tree'),codeBlock=$('code-block'),codeGutter=$('code-gutter'),codeView=$('code-view'),welcomeView=$('welcome-view');
    const curTab=$('cur-tab'),tbFile=$('tb-file'),crumb=$('crumb'),sLang=$('s-lang');
    const mainIn=$('main-in'),mainSend=$('main-send');
    const rpChat=$('rp-chat'),rpIn=$('rp-in'),rpSend=$('rp-send'),rpWelcome=$('rp-welcome');
    const sideChat=$('side-chat'),sideIn=$('side-in'),sideSend=$('side-send');
    const btnDeep=$('btn-deep'),termIn=$('term-in'),term=$('term');
    const btnTheme=$('btn-theme'),darkSwitch=$('dark-switch');

    let curFile=null,curContent='',sid='s_'+Date.now(),rpStarted=false,deepMode=false;
    const I={py:'fab fa-python',js:'fab fa-js-square',html:'fab fa-html5',css:'fab fa-css3-alt',json:'fas fa-brackets-curly',md:'fab fa-markdown',txt:'fas fa-file-alt'};
    const L={py:'python',js:'javascript',html:'html',css:'css',json:'json',md:'markdown',txt:'plaintext'};
    function gi(f){return I[f.split('.').pop().toLowerCase()]||'fas fa-file-code'}
    function gl(f){return L[f.split('.').pop().toLowerCase()]||'plaintext'}

    function setTheme(t){document.documentElement.setAttribute('data-theme',t);localStorage.setItem('dc-theme',t);btnTheme.innerHTML=t==='dark'?'<i class="fas fa-moon"></i>':'<i class="fas fa-sun"></i>';$('s-theme-label').textContent=t==='dark'?'深色':'浅色';darkSwitch.checked=t==='dark';$('hljs-dark').disabled=t!=='dark';$('hljs-light').disabled=t==='dark';if(curFile){codeBlock.className='hljs language-'+gl(curFile.split(/[\\/]/).pop());hljs.highlightElement(codeBlock)}}
    setTheme(localStorage.getItem('dc-theme')||'dark');
    btnTheme.onclick=()=>setTheme(document.documentElement.getAttribute('data-theme')==='dark'?'light':'dark');
    darkSwitch.onchange=()=>setTheme(darkSwitch.checked?'dark':'light');
    $('font-size-select')?.addEventListener('change',e=>{document.body.style.fontSize=e.target.value+'px';localStorage.setItem('dc-fontsize',e.target.value)});
    const fs=localStorage.getItem('dc-fontsize');if(fs){document.body.style.fontSize=fs+'px';if($('font-size-select'))$('font-size-select').value=fs}

    document.querySelectorAll('.ab[data-p]').forEach(el=>{el.onclick=()=>{document.querySelectorAll('.ab').forEach(a=>a.classList.remove('on'));el.classList.add('on');document.querySelectorAll('.sp').forEach(p=>p.classList.remove('on'));const sp=$('sp-'+el.dataset.p);if(sp)sp.classList.add('on')}});
    btnDeep.onclick=()=>{deepMode=!deepMode;btnDeep.classList.toggle('on',deepMode)};

    async function loadFiles(dir='.'){try{const r=await fetch('/api/files?dir='+encodeURIComponent(dir));const files=await r.json();fileTree.innerHTML='';if(dir!=='.'){const up=document.createElement('div');up.className='fi dir';up.innerHTML='<i class="fas fa-arrow-up"></i><span>..</span>';up.onclick=()=>loadFiles(dir.split(/[\\/]/).slice(0,-1).join('/')||'.');fileTree.appendChild(up)}files.forEach(f=>{const el=document.createElement('div');el.className='fi'+(f.t==='dir'?' dir':'');if(f.t==='dir'){el.innerHTML=`<i class="fas fa-folder"></i><span>${f.n}</span>`;el.onclick=()=>loadFiles(f.p)}else{el.innerHTML=`<i class="${gi(f.n)}"></i><span>${f.n}</span>`;el.onclick=()=>openFile(f.p)}fileTree.appendChild(el)})}catch(e){}}
    window.loadFiles=loadFiles;

    async function openFile(path){try{const r=await fetch('/api/file?p='+encodeURIComponent(path));const d=await r.json();if(!d.ok)return;curFile=path;curContent=d.c;const name=path.split(/[\\/]/).pop();const lang=gl(name);curTab.innerHTML=`<i class="${gi(name)}"></i> ${name}`;tbFile.textContent=path;crumb.textContent=path;sLang.textContent=lang;codeBlock.textContent=d.c;codeBlock.className='hljs language-'+lang;hljs.highlightElement(codeBlock);codeGutter.innerHTML=Array.from({length:d.c.split('\n').length},(_,i)=>i+1).join('<br>');welcomeView.classList.add('hidden');codeView.classList.remove('hidden')}catch(e){}}
    window.openFile=openFile;

    function addMsg(el,role,text){if(el===rpChat&&!rpStarted){const w=$('rp-welcome');if(w)w.style.display='none';rpStarted=true}const d=document.createElement('div');d.className=(el===rpChat?'rm ':'am ')+role;d.innerHTML=text.replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/```(\w*)\n([\s\S]*?)```/g,'<pre><code class="language-$1">$2</code></pre>').replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\n/g,'<br>');el.appendChild(d);el.scrollTop=el.scrollHeight;d.querySelectorAll('pre code').forEach(b=>hljs.highlightElement(b))}

    async function sendChat(text,el){if(!text)return;el=el||rpChat;addMsg(el,'user',text);rpIn.value='';mainIn.value='';sideIn.value='';mainSend.disabled=true;addMsg(el,'sys','思考中...');try{const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sid,msg:text,ctx:curContent||null,deep:deepMode})});const d=await r.json();const last=el.lastElementChild;if(last?.classList.contains('sys'))last.remove();addMsg(el,'bot',d.ok?d.reply:'错误: '+d.err)}catch(e){const last=el.lastElementChild;if(last?.classList.contains('sys'))last.remove();addMsg(el,'sys','网络错误')}finally{mainSend.disabled=false;mainIn.focus()}}

    function bind(inp,btn,el){btn.onclick=()=>{const m=inp.value.trim();if(m)sendChat(m,el)};inp.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();btn.click()}}}
    bind(rpIn,rpSend,rpChat);bind(mainIn,mainSend,rpChat);bind(sideIn,sideSend,sideChat);

    $('btn-new').onclick=()=>{sid='s_'+Date.now();rpStarted=false;rpChat.innerHTML='<div class="rw" id="rp-welcome"><i class="fas fa-robot"></i><p>有什么需要帮助的？</p></div>'};
    $('btn-fold').onclick=()=>{const rp=$('rpanel');rp.style.display=rp.style.display==='none'?'':'none'};
    document.querySelectorAll('.qb,.cl').forEach(btn=>{btn.onclick=()=>{const c=btn.dataset.c;sendChat(curFile?`${c} ${curFile.split(/[\\/]/).pop()} 的代码`:c)}});
    termIn.onkeydown=e=>{if(e.key==='Enter'){const cmd=termIn.value.trim();if(cmd){const d=document.createElement('div');d.className='tl2';d.innerHTML=`<span style="color:var(--green)">$</span> ${cmd}`;term.appendChild(d);termIn.value='';if(cmd==='clear')term.innerHTML='';else if(cmd==='ls'){const d2=document.createElement('div');d2.className='tl2';d2.textContent='data/  static/  templates/  tools/  web_app.py';term.appendChild(d2)}else sendChat('终端命令: '+cmd);term.scrollTop=term.scrollHeight}}};
    fetch('/api/me').then(r=>r.json()).then(d=>{if(d.ok)$('tb-user').innerHTML=`<i class="fas fa-user-circle"></i> ${d.name}`});
    $('btn-logout').onclick=()=>location.href='/logout';
    loadFiles();addMsg(rpChat,'sys','欢迎使用 DeepCoding AI编程助手！');
});
