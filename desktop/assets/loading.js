if (new URLSearchParams(location.search).has('failed')) {
  document.getElementById('title').textContent = '工作台暂时无法启动';
  document.getElementById('message').textContent = '已保存的记录仍在本机。请重试；若问题持续，请检查磁盘空间，或将应用版本和发生时间提供给技术支持。';
  const button = document.getElementById('retry'); button.hidden = false;
  button.addEventListener('click', () => { button.disabled = true; window.ruraldocDesktop.retry(); });
}
