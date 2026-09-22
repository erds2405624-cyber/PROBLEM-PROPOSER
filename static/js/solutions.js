// Solution Voting & Adoption Engine
function voteSolution(solutionId) {
    const btn = document.getElementById(`vote-btn-${solutionId}`);
    const countSpan = document.getElementById(`vote-count-${solutionId}`);
    
    if (btn) btn.disabled = true;
    
    fetch(`/api/solutions/${solutionId}/vote`, {
        method: 'POST'
    })
    .then(res => res.json())
    .then(data => {
        if (data.success && countSpan) {
            countSpan.textContent = data.votes;
            if (btn) {
                btn.classList.remove('bg-slate-700', 'text-slate-300');
                btn.classList.add('bg-indigo-600', 'text-white');
            }
        }
    })
    .catch(err => console.error('Error voting:', err))
    .finally(() => {
        if (btn) btn.disabled = false;
    });
}

function adoptSolution(solutionId, issueId) {
    if (!confirm('Are you sure you want to adopt this as the Council\'s Official Preferable Solution?\nThis will be published to the student tracking page.')) {
        return;
    }
    
    fetch(`/api/solutions/${solutionId}/adopt`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            issue_id: issueId,
            actor_name: 'Student Council Leadership'
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            window.location.reload();
        } else {
            alert('Failed to adopt solution: ' + (data.error || 'Unknown error'));
        }
    })
    .catch(err => alert('Network error: ' + err));
}
