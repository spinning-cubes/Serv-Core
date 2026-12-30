(function () {
  const s = document.createElement('script');
  s.src = 'https://cdn.jsdelivr.net/npm/mdui@2/mdui.global.js';
  s.onload = function () {
    document.documentElement.classList.add('mdui-theme-auto');
    if (window.mdui && typeof window.mdui.setColorScheme === 'function') {
      window.mdui.setColorScheme('#6750A4');
    }
  };
  document.head.appendChild(s);
})();