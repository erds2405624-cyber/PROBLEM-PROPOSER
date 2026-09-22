// Kanban Board Interactive Workflow Handling
document.addEventListener('DOMContentLoaded', () => {
    setupKanbanDragDrop();
});

function setupKanbanDragDrop() {
    const cards = document.querySelectorAll('.kanban-card');
    const columns = document.querySelectorAll('.kanban-column');

    cards.forEach(card => {
        card.addEventListener('dragstart', handleDragStart);
        card.addEventListener('dragend', handleDragEnd);
    });

    columns.forEach(column => {
        column.addEventListener('dragover', handleDragOver);
        column.addEventListener('dragenter', handleDragEnter);
        column.addEventListener('dragleave', handleDragLeave);
        column.addEventListener('drop', handleDrop);
    });
}

let draggedCard = null;

function handleDragStart(e) {
    draggedCard = this;
    this.classList.add('opacity-50', 'scale-95');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', this.dataset.issueId);
}

function handleDragEnd(e) {
    this.classList.remove('opacity-50', 'scale-95');
    document.querySelectorAll('.kanban-column').forEach(col => {
        col.classList.remove('bg-indigo-900/20', 'border-indigo-500');
    });
}

function handleDragOver(e) {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
}

function handleDragEnter(e) {
    e.preventDefault();
    this.classList.add('bg-indigo-900/20', 'border-indigo-500');
}

function handleDragLeave(e) {
    this.classList.remove('bg-indigo-900/20', 'border-indigo-500');
}

function handleDrop(e) {
    e.preventDefault();
    this.classList.remove('bg-indigo-900/20', 'border-indigo-500');
    
    if (!draggedCard) return;
    
    const newStatus = this.dataset.status;
    const issueId = draggedCard.dataset.issueId;
    const currentStatus = draggedCard.dataset.currentStatus;
    
    if (newStatus === currentStatus) return;
    
    // Move card visually
    const container = this.querySelector('.kanban-cards-container');
    if (container) {
        container.appendChild(draggedCard);
        draggedCard.dataset.currentStatus = newStatus;
    }
    
    // Update count badges
    updateColumnCounts();
    
    // Call backend API
    fetch(`/api/issues/${issueId}/status`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            status: newStatus,
            actor_name: 'Council Member (Kanban Board)',
            note: `Card moved to ${newStatus}`
        })
    })
    .then(res => res.json())
    .then(data => {
        if (!data.success) {
            alert('Failed to update issue status. Please refresh.');
            window.location.reload();
        }
    })
    .catch(err => {
        console.error('Error updating status:', err);
        alert('Network error updating issue status.');
    });
}

function updateColumnCounts() {
    document.querySelectorAll('.kanban-column').forEach(col => {
        const countBadge = col.querySelector('.kanban-count-badge');
        const count = col.querySelectorAll('.kanban-card').length;
        if (countBadge) countBadge.textContent = count;
    });
}

// Quick status change from card action menu
function quickMoveStatus(issueId, targetStatus) {
    fetch(`/api/issues/${issueId}/status`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            status: targetStatus,
            actor_name: 'Council Member (Quick Action)',
            note: `Status adjusted to ${targetStatus}`
        })
    })
    .then(res => res.json())
    .then(data => {
        if (data.success) {
            window.location.reload();
        } else {
            alert('Error updating status: ' + data.error);
        }
    });
}
