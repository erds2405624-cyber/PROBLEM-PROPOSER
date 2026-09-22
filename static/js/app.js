// Campus Resolution Portal Common JS

function handleSignOut() {
  if (confirm('Are you sure you want to sign out?')) {
    fetch('/api/auth/logout', { method: 'POST' }).then(() => {
      window.location.href = '/login';
    });
  }
}

function updateCountdowns() {
  const elements = document.querySelectorAll('.countdown-badge');
  const now = new Date();

  elements.forEach(el => {
    const deadlineStr = el.getAttribute('data-deadline');
    if (!deadlineStr) return;

    const timerText = el.querySelector('.timer-text');
    if (!timerText) return;

    const deadline = new Date(deadlineStr.replace(' ', 'T'));
    const diffMs = deadline - now;

    if (isNaN(diffMs)) {
      timerText.textContent = 'Window Active';
      return;
    }

    if (diffMs <= 0) {
      timerText.textContent = 'Window Concluded';
      el.className = 'countdown-badge text-xs font-mono font-semibold px-2.5 py-0.5 bg-slate-200 text-slate-600 rounded-lg flex items-center space-x-1';
    } else {
      const days = Math.floor(diffMs / (1000 * 60 * 60 * 24));
      const hours = Math.floor((diffMs % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60));
      const minutes = Math.floor((diffMs % (1000 * 60 * 60)) / (1000 * 60));
      const seconds = Math.floor((diffMs % (1000 * 60)) / 1000);

      timerText.textContent = `${days}d ${hours}h ${minutes}m ${seconds}s left`;
    }
  });
}

async function simulateFastForward() {
  try {
    const res = await fetch('/api/simulate/fast-forward', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    });
    const data = await res.json();
    alert(data.message);
    window.location.reload();
  } catch (err) {
    console.error(err);
  }
}

setInterval(updateCountdowns, 1000);
