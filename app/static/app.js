(() => {
  const shell = document.querySelector('[data-exam-timer]');
  if (!shell || !shell.dataset.examTimer) return;
  let remaining = Number(shell.dataset.examTimer);
  const timer = document.getElementById('timer');
  const form = document.getElementById(shell.dataset.finishForm);
  const tick = () => {
    const minutes = Math.floor(remaining / 60);
    const seconds = remaining % 60;
    timer.textContent = `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
    if (remaining <= 0) {
      form.submit();
      return;
    }
    remaining -= 1;
    window.setTimeout(tick, 1000);
  };
  tick();
})();
