(function(){
  var sid=localStorage.getItem('sa_sid');
  if(!sid){sid=(crypto.randomUUID?crypto.randomUUID():String(Date.now())+Math.random().toString(36).slice(2));localStorage.setItem('sa_sid',sid)}
  var root=document.getElementById('chat-root'); if(!root) return;
  var log=root.querySelector('.chat-log'),chips=root.querySelector('.chips'),form=root.querySelector('form'),input=root.querySelector('input');
  var lastHuman=0,greeted=false;
  function add(cls,text,sources){
    var d=document.createElement('div');d.className='msg '+cls;
    if(cls==='human'){var w=document.createElement('div');w.className='who';w.textContent='店家夥伴';d.appendChild(w)}
    var n=sources&&sources.length?sources.length:0,snips=[];
    text.split(/(\[\d\])/).forEach(function(part){
      var m=/^\[(\d)\]$/.exec(part);
      if(m&&+m[1]<=n){var sup=document.createElement('sup'),b=document.createElement('button');b.type='button';b.textContent='['+m[1]+']';
        b.onclick=function(){var el=snips[+m[1]-1];if(el)el.classList.toggle('open')};sup.appendChild(b);d.appendChild(sup)}
      else d.appendChild(document.createTextNode(part));
    });
    if(n){var s=document.createElement('div');s.className='src';var ol=document.createElement('ol');
      sources.forEach(function(x,i){var li=document.createElement('li'),b=document.createElement('button'),sn=document.createElement('div');
        b.type='button';b.textContent='['+(i+1)+'] '+x.title;sn.className='snip';sn.textContent=x.snippet;snips.push(sn);
        b.onclick=function(){sn.classList.toggle('open')};li.appendChild(b);li.appendChild(sn);ol.appendChild(li)});
      s.appendChild(ol);d.appendChild(s)}
    var row=document.createElement('div');row.className='crow '+cls;
    if(cls!=='user'){var a=document.createElement('span');a.className='ava';a.textContent=(root.dataset.shop||'店').charAt(0);row.appendChild(a)}
    row.appendChild(d);
    var tm=document.createElement('span');tm.className='time';var n2=new Date();tm.textContent=('0'+n2.getHours()).slice(-2)+':'+('0'+n2.getMinutes()).slice(-2);row.appendChild(tm);
    log.appendChild(row);log.scrollTop=log.scrollHeight;
  }
  function setChips(list){
    chips.textContent='';
    (list||[]).forEach(function(c){var b=document.createElement('button');b.type='button';b.textContent=c;b.onclick=function(){send(c)};chips.appendChild(b)});
  }
  function send(text){
    text=text.trim();if(!text)return;
    add('user',text);setChips([]);input.value='';
    fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session:sid,message:text})})
      .then(function(r){if(!r.ok)throw 0;return r.json()})
      .then(function(j){if(j.reply){add('bot',j.reply,j.sources);setChips(j.chips)}})
      .catch(function(){add('bot','連線發生問題，請稍後再試。')});
  }
  function poll(){
    fetch('/api/chat/'+sid+'/messages?after='+lastHuman).then(function(r){return r.json()}).then(function(j){
      j.messages.forEach(function(m){lastHuman=m.id;add('human',m.text)})}).catch(function(){});
  }
  form.onsubmit=function(e){e.preventDefault();send(input.value)};
  window.saOpen=function(){
    if(!greeted){greeted=true;add('bot',root.dataset.greeting||('您好，歡迎來到'+(root.dataset.shop||'本店')+'。'));setChips((root.dataset.chips||'').split('|').filter(Boolean))}
    input.focus();
  };
  setInterval(poll,5000);
  window.saAsk=function(t){var w=document.getElementById('widget'),l=document.getElementById('launcher');if(w&&l&&!w.classList.contains('open'))l.click();send(t)};
  var launcher=document.getElementById('launcher'),widget=document.getElementById('widget');
  if(launcher){
    launcher.onclick=function(){var o=widget.classList.toggle('open');launcher.textContent=o?'關閉':'線上客服';if(o)saOpen()};
    var x=document.getElementById('widget-close');if(x)x.onclick=function(){launcher.click()};
  }else saOpen();
})();
