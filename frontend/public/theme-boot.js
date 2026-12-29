;(function () {
  try {
    var stored = localStorage.getItem('corax.theme')
    var loginScreen = location.pathname === '/login'
    var dark = loginScreen
      ? window.matchMedia('(prefers-color-scheme: dark)').matches
      : stored === 'dark' ||
        (stored !== 'light' && window.matchMedia('(prefers-color-scheme: dark)').matches)
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light')
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
  } catch (e) {
    document.documentElement.setAttribute('data-theme', 'light')
  }
  try {
    if (CSS.supports('-moz-appearance', 'none')) {
      document.documentElement.classList.add('is-gecko')
    }
  } catch (e) {}
})()
