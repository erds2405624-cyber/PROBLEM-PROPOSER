// Dashboard Charts & Interactive Controls
document.addEventListener('DOMContentLoaded', () => {
    initCharts();
    setupFilters();
});

function initCharts() {
    const categoryCanvas = document.getElementById('categoryChart');
    const urgencyCanvas = document.getElementById('urgencyChart');
    
    if (!categoryCanvas || !urgencyCanvas) return;
    
    fetch('/api/stats')
        .then(res => res.json())
        .then(stats => {
            // Category Chart (Doughnut)
            const catLabels = stats.categories.map(c => c.category);
            const catData = stats.categories.map(c => c.count);
            
            const catColors = [
                '#6366f1', '#ec4899', '#3b82f6', '#10b981', 
                '#f59e0b', '#8b5cf6', '#14b8a6', '#f43f5e'
            ];
            
            new Chart(categoryCanvas.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: catLabels,
                    datasets: [{
                        data: catData,
                        backgroundColor: catColors.slice(0, catLabels.length),
                        borderWidth: 2,
                        borderColor: '#1e293b'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: {
                                color: '#94a3b8',
                                boxWidth: 12,
                                padding: 12,
                                font: { size: 11, family: 'Inter' }
                            }
                        }
                    },
                    cutout: '65%'
                }
            });
            
            // Urgency & Status Bar Chart
            const urgLabels = ['Critical', 'High', 'Medium', 'Low'];
            const urgCounts = urgLabels.map(lvl => {
                const found = stats.urgencies.find(u => u.urgency === lvl);
                return found ? found.count : 0;
            });
            
            new Chart(urgencyCanvas.getContext('2d'), {
                type: 'bar',
                data: {
                    labels: urgLabels,
                    datasets: [{
                        label: 'Total Issues',
                        data: urgCounts,
                        backgroundColor: ['#ef4444', '#f97316', '#eab308', '#3b82f6'],
                        borderRadius: 6,
                        borderSkipped: false
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {
                        y: {
                            beginAtZero: true,
                            grid: { color: 'rgba(255, 255, 255, 0.05)' },
                            ticks: { color: '#94a3b8', precision: 0, font: { family: 'Inter' } }
                        },
                        x: {
                            grid: { display: false },
                            ticks: { color: '#94a3b8', font: { family: 'Inter' } }
                        }
                    },
                    plugins: {
                        legend: { display: false }
                    }
                }
            });
        })
        .catch(err => console.error('Error loading chart stats:', err));
}

function setupFilters() {
    const statusSelect = document.getElementById('filter-status');
    const categorySelect = document.getElementById('filter-category');
    const urgencySelect = document.getElementById('filter-urgency');
    const searchInput = document.getElementById('search-input');
    
    function applyFilters() {
        const params = new URLSearchParams();
        if (statusSelect && statusSelect.value !== 'All') params.set('status', statusSelect.value);
        if (categorySelect && categorySelect.value !== 'All') params.set('category', categorySelect.value);
        if (urgencySelect && urgencySelect.value !== 'All') params.set('urgency', urgencySelect.value);
        if (searchInput && searchInput.value.trim() !== '') params.set('search', searchInput.value.trim());
        
        window.location.search = params.toString();
    }
    
    if (statusSelect) statusSelect.addEventListener('change', applyFilters);
    if (categorySelect) categorySelect.addEventListener('change', applyFilters);
    if (urgencySelect) urgencySelect.addEventListener('change', applyFilters);
    
    if (searchInput) {
        let debounceTimer;
        searchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                applyFilters();
            }
        });
    }
}

// Simulator Trigger for live testing
function triggerSimulatedSubmission() {
    const btn = document.getElementById('simulate-webhook-btn');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<svg class="animate-spin -ml-1 mr-2 h-4 w-4 text-white inline" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg> Simulating Form Submission...';
    }
    
    fetch('/api/webhook/simulate', { method: 'POST' })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                alert(`✨ Google Form Response Simulated!\nTicket Created: ${data.ticket_id}\nProblem: ${data.payload.title}`);
                window.location.reload();
            } else {
                alert('Simulation failed: ' + data.error);
            }
        })
        .catch(err => {
            alert('Error running simulator: ' + err);
        })
        .finally(() => {
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '⚡ Simulate Google Form Submission';
            }
        });
}
