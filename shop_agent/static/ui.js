/* Small UI behaviours that used to be inline handlers; keeping them here lets the CSP forbid inline scripts. */
(function(){
  document.addEventListener('click',function(e){
    var t=e.target.closest&&e.target.closest('[data-click]');
    if(t){var el=document.querySelector(t.getAttribute('data-click'));if(el)el.click();return}
    t=e.target.closest&&e.target.closest('[data-ask]');
    if(t&&window.saAsk)window.saAsk(t.textContent);
  });
  document.addEventListener('submit',function(e){
    var m=e.target.getAttribute&&e.target.getAttribute('data-confirm');
    if(m&&!window.confirm(m))e.preventDefault();
  });
  document.addEventListener('change',function(e){
    var i=e.target;
    if(i.hasAttribute&&i.hasAttribute('data-fname')){
      var s=i.parentNode.querySelector('.fname');
      if(s)s.textContent=i.files[0]?i.files[0].name:'尚未選擇';
    }
  });
})();
