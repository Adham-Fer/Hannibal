const API_URL = 'http://localhost:8000';

let sessionId = localStorage.getItem('leasing_chat_session_id');
if (!sessionId) {
  sessionId = crypto.randomUUID();
  localStorage.setItem('leasing_chat_session_id', sessionId);
}

let balanceChart = null;
let breakdownChart = null;

document.addEventListener('DOMContentLoaded', function () {

  // ── MODE SWITCH ──────────────────────────────────────────────────
  const modeButtons = document.querySelectorAll('.mode-switch button');
  const chatApp = document.querySelector('.chat-app');

  modeButtons.forEach(btn => {
    btn.addEventListener('click', function () {
      modeButtons.forEach(b => b.classList.remove('active'));
      this.classList.add('active');
      chatApp.classList.remove('mode-information', 'mode-simulation');
      chatApp.classList.add(`mode-${this.getAttribute('data-mode')}`);
    });
  });

  // ── CHAT ─────────────────────────────────────────────────────────
  const messages = document.querySelector('.messages');
  const composer = document.querySelector('.composer');
  const promptInput = document.getElementById('prompt');

  // Affiche la réponse de l'assistant dans une bulle de chat : sépare le texte
  // en paragraphes et convertit les lignes commençant par "-" ou "*" en liste
  // à puces. Affiche un message par défaut si la réponse est vide.
  function renderAssistantResponse(bubble, text) {
    bubble.textContent = '';
    const normalized = String(text || '').replace(/\r\n/g, '\n').trim();
    if (!normalized) {
      const p = document.createElement('p');
      p.textContent = "Je n'ai pas trouvé de réponse exploitable.";
      bubble.appendChild(p);
      return;
    }
    let list = null;
    normalized.split('\n').forEach(line => {
      const trimmed = line.trim();
      if (!trimmed) { list = null; return; }
      const bullet = trimmed.match(/^[-*]\s+(.+)$/);
      if (bullet) {
        if (!list) { list = document.createElement('ul'); bubble.appendChild(list); }
        const li = document.createElement('li');
        li.textContent = bullet[1];
        list.appendChild(li);
        return;
      }
      list = null;
      const p = document.createElement('p');
      p.textContent = trimmed;
      bubble.appendChild(p);
    });
  }

  // Crée et insère un nouveau message dans la zone de chat (.messages), avec
  // l'avatar correspondant au rôle ('user' ou 'assistant'), puis fait défiler
  // automatiquement la conversation vers le bas. Retourne l'élément "bulle"
  // afin que l'appelant puisse mettre à jour son contenu plus tard (ex :
  // remplacer "Je réfléchis…" par la vraie réponse une fois reçue).
  function addMessage(role, text) {
    const article = document.createElement('article');
    article.classList.add('message', role);
    if (role === 'assistant') {
      const img = document.createElement('img');
      img.src = 'media/logo.png'; img.alt = 'HL'; img.classList.add('avatar');
      article.appendChild(img);
    }
    const bubble = document.createElement('div');
    bubble.classList.add('bubble');
    if (role === 'assistant') {
      renderAssistantResponse(bubble, text);
    } else {
      const p = document.createElement('p');
      p.textContent = text;
      bubble.appendChild(p);
    }
    article.appendChild(bubble);
    if (role === 'user') {
      const span = document.createElement('span');
      span.classList.add('avatar'); span.textContent = 'U';
      article.appendChild(span);
    }
    messages.appendChild(article);
    messages.scrollTop = messages.scrollHeight;
    return bubble;
  }

  // Gère l'envoi d'un message de chat : affiche le message utilisateur,
  // affiche une bulle d'attente, appelle l'API /chat du backend, puis
  // remplace la bulle d'attente par la réponse réelle (ou un message
  // d'erreur si le serveur est inaccessible).
  composer.addEventListener('submit', async function (e) {
    e.preventDefault();
    const msg = promptInput.value.trim();
    if (!msg) return;
    addMessage('user', msg);
    promptInput.value = '';
    const bubble = addMessage('assistant', 'Je réfléchis…');
    try {
      const res = await fetch(`${API_URL}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, message: msg }),
      });
      const data = await res.json();
      renderAssistantResponse(bubble, data.response);
    } catch {
      renderAssistantResponse(bubble, 'Erreur : impossible de contacter le serveur.');
    }
  });

  // ── SIMULATION FORM ──────────────────────────────────────────────
  const simForm      = document.getElementById('simulation-form');
  const simBtn       = document.getElementById('simulate-btn');
  const budgetInput    = document.getElementById('budget-initial');
  const salaireInput   = document.getElementById('salaire');
  const dureeSelect    = document.getElementById('duree');
  const optionProfile  = document.getElementById('option-profile');
  const budgetHint     = document.getElementById('budget-hint');
  const hintText       = document.getElementById('hint-text');

  // Met à jour l'indication de mensualité maximale recommandée (35% du
  // salaire saisi), affichée sous le formulaire de simulation pour guider
  // l'utilisateur avant même de lancer la simulation.
  function updateHint() {
    const salaire = parseFloat(salaireInput.value);
    if (!salaire || salaire <= 0) { budgetHint.style.display = 'none'; return; }
    budgetHint.style.display = 'block';
    hintText.textContent = `Mensualité max recommandée : ${fmtCur(salaire * 0.35)} (35% du salaire)`;
  }

  salaireInput.addEventListener('input', updateHint);
  dureeSelect.addEventListener('change', updateHint);

  // Gère la soumission du formulaire de simulation : valide les champs
  // saisis côté client, appelle l'API /simulate du backend, puis affiche
  // soit les résultats (renderResults) soit un message d'erreur.
  simForm.addEventListener('submit', async function (e) {
    e.preventDefault();
    const budget = parseFloat(budgetInput.value);
    const salaire = parseFloat(salaireInput.value);
    const duree = parseInt(dureeSelect.value);
    const profile = optionProfile.value;

    if (isNaN(budget) || budget < 0) { showError('Veuillez saisir un budget initial valide.'); return; }
    if (isNaN(salaire) || salaire <= 0) { showError('Veuillez saisir un salaire mensuel valide.'); return; }

    setLoading(true);
    try {
      const res = await fetch(`${API_URL}/simulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ budget_initial: budget, salaire, duree_mois: duree, option_profile: profile }),
      });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Erreur serveur');
      }
      const data = await res.json();
      renderResults(data);
    } catch (err) {
      showError(err.message || 'Impossible de contacter le serveur.');
    } finally {
      setLoading(false);
    }
  });

  // ── STATE HELPERS ────────────────────────────────────────────────
  const elEmpty   = document.getElementById('results-empty');
  const elLoading = document.getElementById('results-loading');
  const elError   = document.getElementById('results-error');
  const elData    = document.getElementById('results-data');

  // Masque les quatre panneaux d'état des résultats (vide, chargement,
  // erreur, données) avant d'en afficher un seul, pour éviter qu'ils ne se
  // superposent.
  function hideAll() {
    elEmpty.style.display   = 'none';
    elLoading.style.display = 'none';
    elError.style.display   = 'none';
    elData.style.display    = 'none';
  }

  // Bascule l'interface en mode "chargement" pendant l'appel à /simulate :
  // affiche le panneau de chargement et désactive le bouton de soumission
  // (on=true), ou restaure le bouton normal une fois la requête terminée
  // (on=false).
  function setLoading(on) {
    if (on) {
      hideAll();
      elLoading.style.display = 'flex';
      simBtn.disabled = true;
      simBtn.textContent = 'Simulation en cours…';
    } else {
      simBtn.disabled = false;
      simBtn.textContent = 'Lancer la simulation';
    }
  }

  // Affiche le panneau d'erreur de la simulation avec le message fourni
  // (erreur de validation du backend ou erreur réseau).
  function showError(msg) {
    hideAll();
    elError.style.display = 'block';
    document.getElementById('error-message').textContent = msg;
  }

  // ── RENDER RESULTS ───────────────────────────────────────────────
  // Point d'entrée de l'affichage des résultats de simulation : déclenche
  // le rendu des 3 options de véhicules, des métriques, de l'analyse
  // comparative, de l'explication et des graphiques, puis affiche le
  // panneau de données.
  function renderResults(data) {
    const { options, summary, schedule, explanation } = data;
    renderOptions(options);
    renderMetrics(summary);
    renderComparison(options);
    renderExplanation(explanation);
    renderCharts(schedule, summary);
    hideAll();
    elData.style.display = 'flex';
  }

  // Affiche les 3 options de véhicules proposées sous forme de cartes
  // (marque, modèle, prix, apport, mensualité, durée, coût total), avec un
  // badge "Recommandé" sur la première option et un badge "Abordable" /
  // "Sous réserve" selon le champ abordable de chaque option.
  function renderOptions(options) {
    const grid = document.getElementById('options-grid');
    if (!options || !options.length) { grid.innerHTML = ''; return; }
    grid.innerHTML = options.map(o => `
      <div class="vehicle-card option-card ${o.recommended ? 'recommended' : ''}">
        <div class="vehicle-header">
          <div class="vehicle-name">
            <h3>${esc(o.marque)} ${esc(o.modele)}</h3>
            <p>${esc(o.sous_modele)}${o.gamme ? ' · ' + esc(o.gamme) : ''}</p>
          </div>
          <div class="option-badges">
            ${o.recommended ? '<span class="badge badge-recommended">Recommandé</span>' : ''}
            ${o.abordable ? '<span class="badge badge-ok">Abordable</span>' : '<span class="badge badge-warn">Sous réserve</span>'}
          </div>
        </div>
        <div class="vehicle-metrics">
          <div class="metric-item">
            <span class="metric-label">Prix véhicule</span>
            <span class="metric-value">${fmtCur(o.prix_dt)}</span>
          </div>
          <div class="metric-item">
            <span class="metric-label">Apport initial</span>
            <span class="metric-value">${fmtCur(o.apport)}</span>
          </div>
          <div class="metric-item highlight">
            <span class="metric-label">Mensualité</span>
            <span class="metric-value">${fmtCur(o.mensualite)}</span>
          </div>
          <div class="metric-item">
            <span class="metric-label">Durée</span>
            <span class="metric-value">${o.duree_mois} mois</span>
          </div>
          <div class="metric-item">
            <span class="metric-label">Coût total</span>
            <span class="metric-value">${fmtCur(o.cout_total)}</span>
          </div>
          <div class="metric-item">
            <span class="metric-label">Intérêts</span>
            <span class="metric-value">${fmtCur(o.interets_total)}</span>
          </div>
        </div>
      </div>`).join('');
  }

  // Affiche les quatre indicateurs clés de la simulation : coût total,
  // total des intérêts, taux annuel, et taux d'endettement (mensualité /
  // mensualité maximale autorisée, en pourcentage).
  function renderMetrics(s) {
    const ratio = s.mensualite_max > 0 ? Math.round((s.mensualite / s.mensualite_max) * 100) : 0;
    document.getElementById('metrics-grid').innerHTML = `
      <div class="metric-card">
        <div class="metric-card-value">${fmtCur(s.cout_total)}</div>
        <div class="metric-card-label">Coût total</div>
      </div>
      <div class="metric-card">
        <div class="metric-card-value">${fmtCur(s.interets_total)}</div>
        <div class="metric-card-label">Total intérêts</div>
      </div>
      <div class="metric-card">
        <div class="metric-card-value">${(s.taux_annuel * 100).toFixed(1)}%</div>
        <div class="metric-card-label">Taux annuel</div>
      </div>
      <div class="metric-card">
        <div class="metric-card-value">${ratio}%</div>
        <div class="metric-card-label">Taux d'endettement</div>
      </div>`;
  }

  // Affiche un tableau comparatif entre les 3 options de véhicules
  // (mensualité, durée, coût total, intérêts, abordabilité), avec mise en
  // évidence de la meilleure valeur de chaque ligne (mensualité et coût
  // total les plus bas).
  function renderComparison(options) {
    const container = document.getElementById('comparison-card');
    if (!options || options.length < 2) {
      container.innerHTML = '';
      return;
    }

    const cheapestMonthly = Math.min(...options.map(o => o.mensualite));
    const cheapestTotal = Math.min(...options.map(o => o.cout_total));

    container.innerHTML = `
      <table class="comparison-table">
        <thead>
          <tr>
            <th>Véhicule</th>
            <th>Mensualité</th>
            <th>Durée</th>
            <th>Coût total</th>
            <th>Intérêts</th>
            <th>Statut</th>
          </tr>
        </thead>
        <tbody>
          ${options.map(o => `
            <tr class="${o.recommended ? 'selected' : ''}">
              <td>${esc(o.marque)} ${esc(o.modele)}</td>
              <td class="${o.mensualite === cheapestMonthly ? 'best-value' : ''}">${fmtCur(o.mensualite)}</td>
              <td>${o.duree_mois} mois</td>
              <td class="${o.cout_total === cheapestTotal ? 'best-value' : ''}">${fmtCur(o.cout_total)}</td>
              <td>${fmtCur(o.interets_total)}</td>
              <td><span class="comparison-pill">${o.abordable ? 'Adapté' : 'Sous réserve'}</span></td>
            </tr>
          `).join('')}
        </tbody>
      </table>`;
  }

  // Affiche le texte d'explication généré par le backend (processus de
  // paiement + brève justification du véhicule choisi).
  function renderExplanation(text) {
    document.getElementById('explanation-text').textContent = text || '';
  }

  // Construit les deux graphiques Chart.js de la simulation : un graphique
  // en ligne montrant l'évolution du capital restant dû mois par mois
  // (échantillonné à 24 points max pour rester lisible), et un graphique en
  // anneau ("doughnut") montrant la répartition du coût total entre apport,
  // capital financé et intérêts. Détruit les instances de graphiques
  // précédentes avant d'en créer de nouvelles pour éviter les fuites
  // mémoire / doublons sur Canvas.
  function renderCharts(schedule, summary) {
    if (balanceChart)   { balanceChart.destroy();   balanceChart   = null; }
    if (breakdownChart) { breakdownChart.destroy(); breakdownChart = null; }

    // Sample at most 24 points for the line chart
    const step = Math.max(1, Math.ceil(schedule.length / 24));
    const sampled = schedule.filter((_, i) => i % step === 0 || i === schedule.length - 1);

    // Chart 1 – Capital restant (line)
    balanceChart = new Chart(
      document.getElementById('chart-balance').getContext('2d'),
      {
        type: 'line',
        data: {
          labels: sampled.map(r => `M${r.month}`),
          datasets: [{
            label: 'Capital restant',
            data: sampled.map(r => r.balance),
            borderColor: '#99120f',
            backgroundColor: 'rgba(153,18,15,0.10)',
            fill: true,
            tension: 0.35,
            pointRadius: schedule.length > 24 ? 0 : 3,
            pointHoverRadius: 5,
          }],
        },
        options: {
          responsive: true,
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { label: ctx => fmtCur(ctx.parsed.y) } },
          },
          scales: {
            x: { title: { display: true, text: 'Mois' }, ticks: { maxTicksLimit: 8 } },
            y: {
              beginAtZero: true,
              title: { display: true, text: 'TND' },
              ticks: { callback: v => fmtShort(v) },
            },
          },
        },
      }
    );

    // Chart 2 – Répartition (doughnut)
    breakdownChart = new Chart(
      document.getElementById('chart-breakdown').getContext('2d'),
      {
        type: 'doughnut',
        data: {
          labels: ['Apport initial', 'Capital financé', 'Intérêts'],
          datasets: [{
            data: [summary.apport, summary.montant_finance, summary.interets_total],
            backgroundColor: ['#99120f', '#c84a45', '#f0a8a6'],
            borderColor: '#ffffff',
            borderWidth: 3,
          }],
        },
        options: {
          responsive: true,
          cutout: '58%',
          plugins: {
            legend: { position: 'bottom', labels: { padding: 14, font: { size: 12 } } },
            tooltip: { callbacks: { label: ctx => `${ctx.label} : ${fmtCur(ctx.parsed)}` } },
          },
        },
      }
    );
  }

  // ── FORMATTERS ───────────────────────────────────────────────────
  // Formate un nombre en montant en dinars tunisiens (TND), sans décimales,
  // avec les séparateurs de milliers de la locale fr-TN (ex : 1500 -> "1 500 TND").
  function fmtCur(v) {
    return new Intl.NumberFormat('fr-TN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })
      .format(Math.round(v)) + ' TND';
  }

  // Formate un nombre en version courte pour les axes de graphiques
  // (ex : 12000 -> "12k"), afin de garder les libellés compacts.
  function fmtShort(v) {
    return v >= 1000 ? (v / 1000).toFixed(0) + 'k' : String(Math.round(v));
  }

  // Échappe les caractères HTML spéciaux d'une chaîne avant de l'insérer
  // dans du innerHTML, afin de prévenir les injections XSS lorsque des
  // données provenant du backend (ex : marque, modèle du véhicule) sont
  // affichées.
  function esc(s) {
    return String(s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

});
