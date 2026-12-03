
       Chart.defaults.font.family = "'JetBrains Mono', monospace";

const MONEDAS_HIST_META = {
    USD: { nombre: "Dólar BCV", colorVar: "--accent-cobalt" },
    EUR: { nombre: "Euro BCV", colorVar: "--accent-cyan" },
    USDT: { nombre: "USDT / Paralelo", colorVar: "--accent-emerald" }
};

let tasasActuales = { USD: 0, EUR: 0, USDT: 0, BS: 1 };
let monedaHistorico = "USD";
let historicoCache = { USD: null, EUR: null, USDT: null };
let rangoDias = 30;
let lineChartInst = null;
let barChartInst = null;
let historial = [];
let imagenPendiente = null;
let controladorConsulta = null;

const chatView = document.getElementById("view-chat");
const chatBox = document.getElementById("chat-box");
const inputBoxEl = document.getElementById("input-box");
const inputEl = document.getElementById("user-input");
const sendBtn = document.getElementById("send-btn");
const sidebarEl = document.getElementById("sidebar");
const backdropEl = document.getElementById("sidebar-backdrop");
const SEND_BTN_HTML_ORIGINAL = sendBtn ? sendBtn.innerHTML : "➤";

function toggleSidebar() {
    const estaColapsado = sidebarEl.classList.toggle("collapsed");
    if (window.innerWidth <= 820) {
        backdropEl.classList.toggle("visible", !estaColapsado);
    }
}

function cerrarSidebarMovil() {
    sidebarEl.classList.add("collapsed");
    backdropEl.classList.remove("visible");
}

function toggleTema() {
    const html = document.documentElement;
    const esOscuro = html.getAttribute("data-theme") === "dark";
    html.setAttribute("data-theme", esOscuro ? "light" : "dark");
    document.getElementById("theme-label").textContent = esOscuro ? "Claro" : "Oscuro";
    document.getElementById("theme-icon").textContent = esOscuro ? "☀️" : "🌙";
    if (document.getElementById("view-graficos").classList.contains("active")) {
        renderizarGraficas();
    }
}

function cambiarVista(vista, reiniciarChat = false) {
    document.querySelectorAll(".view-section").forEach(v => v.classList.remove("active"));
    document.querySelectorAll(".nav-item").forEach(n => n.classList.remove("active"));
    document.getElementById(`view-${vista}`).classList.add("active");
    document.getElementById(`nav-${vista}`).classList.add("active");

    if (vista === "chat" && reiniciarChat) {
        if (controladorConsulta) controladorConsulta.abort();
        historial = [];
        chatBox.innerHTML = "";
        limpiarImagen();
        chatView.classList.add("is-empty");
    }
    if (vista === "graficos") {
        cargarHistorico(monedaHistorico);
        renderizarGraficas();
    }
    if (vista === "calculadora") calcularManual();
    if (window.innerWidth <= 820) cerrarSidebarMovil();
}

function cargarArchivoImagen(file) {
    if (!file || !file.type.startsWith("image/")) return;

    const reader = new FileReader();
    reader.onload = (e) => {
        const img = new Image();
        img.onload = () => {
            const maxW = 1024;
            let w = img.width;
            let h = img.height;
            if (w > maxW) {
                h = Math.round((h * maxW) / w);
                w = maxW;
            }
            const canvas = document.createElement("canvas");
            canvas.width = w;
            canvas.height = h;
            canvas.getContext("2d").drawImage(img, 0, 0, w, h);

            const dataUrl = canvas.toDataURL("image/jpeg", 0.85);
            imagenPendiente = {
                dataUrl,
                base64: dataUrl.split(",")[1],
                mime_type: "image/jpeg"
            };
            document.getElementById("preview-thumb").src = dataUrl;
            document.getElementById("image-preview-bar").classList.add("visible");
            inputEl.focus();
        };
        img.src = e.target.result;
    };
    reader.readAsDataURL(file);
}

function procesarImagen(event) {
    cargarArchivoImagen(event.target.files[0]);
}

function limpiarImagen() {
    imagenPendiente = null;
    document.getElementById("image-input").value = "";
    document.getElementById("image-preview-bar").classList.remove("visible");
}

document.addEventListener("paste", (e) => {
    if (!chatView.classList.contains("active")) return;
    const items = (e.clipboardData || e.originalEvent?.clipboardData)?.items;
    if (!items) return;

    for (const item of items) {
        if (item.type.startsWith("image/")) {
            e.preventDefault();
            const file = item.getAsFile();
            cargarArchivoImagen(file);
            break;
        }
    }
});

inputBoxEl.addEventListener("dragover", (e) => {
    e.preventDefault();
    inputBoxEl.classList.add("drag-over");
});
inputBoxEl.addEventListener("dragleave", () => {
    inputBoxEl.classList.remove("drag-over");
});
inputBoxEl.addEventListener("drop", (e) => {
    e.preventDefault();
    inputBoxEl.classList.remove("drag-over");
    const file = e.dataTransfer?.files?.[0];
    if (file && file.type.startsWith("image/")) {
        cargarArchivoImagen(file);
    }
});

async function cargarTasas(forzar = false) {
    document.getElementById("val-usd").textContent = "...";
    document.getElementById("val-eur").textContent = "...";
    document.getElementById("val-usdt").textContent = "...";

    try {
        const res = await fetch(`/api/tasas${forzar ? "?force=1" : ""}`);
        const data = await res.json();
        tasasActuales.USD = data.usd || 0;
        tasasActuales.EUR = data.eur || 0;
        tasasActuales.USDT = data.usdt || 0;

        const fmt = (n) => n ? n.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "Error";
        document.getElementById("val-usd").textContent = fmt(data.usd);
        document.getElementById("val-eur").textContent = fmt(data.eur);
        document.getElementById("val-usdt").textContent = fmt(data.usdt);

        const hoy = new Date().toLocaleDateString("es-VE", { day: "2-digit", month: "2-digit", year: "numeric" });
        document.getElementById("fecha-actual").textContent = `${hoy} · ${data.hora}`;

        actualizarKPIs();
        calcularManual();
        if (document.getElementById("view-graficos").classList.contains("active")) renderizarGraficas();
    } catch (err) {
        document.getElementById("fecha-actual").textContent = "Error de conexión";
    }
}

function cambiarMonedaHistorico(moneda) {
    monedaHistorico = moneda;
    const info = MONEDAS_HIST_META[moneda];

    document.querySelectorAll(".curr-tab").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.curr === moneda);
    });

    document.getElementById("tabla-titulo").textContent = `Histórico ${info.nombre} (Últimos 30 días)`;
    document.getElementById("th-moneda").textContent = `${info.nombre} (Bs.)`;
    document.getElementById("line-chart-title").textContent = `Evolución ${info.nombre} (Bs.)`;

    cargarHistorico(moneda);
}

async function cargarHistorico(moneda = monedaHistorico) {
    if (Array.isArray(historicoCache[moneda])) {
        renderizarGraficas();
        renderizarTabla();
        return;
    }

    document.getElementById("tabla-historico-body").innerHTML =
        `<tr><td colspan="3" style="text-align:center; color:var(--text-secondary);">Cargando histórico de ${MONEDAS_HIST_META[moneda].nombre}...</td></tr>`;

    try {
        const res = await fetch(`/api/historico?moneda=${moneda}`);
        const data = await res.json();
        if (Array.isArray(data)) {
            historicoCache[moneda] = data;
            if (moneda === monedaHistorico) {
                renderizarGraficas();
                renderizarTabla();
            }
        }
    } catch (e) {
        document.getElementById("tabla-historico-body").innerHTML =
            `<tr><td colspan="3" style="text-align:center;">Error al cargar el histórico.</td></tr>`;
    }
}

function actualizarKPIs() {
    const { USD, USDT } = tasasActuales;
    if (USD > 0 && USDT > 0) {
        const brecha = ((USDT - USD) / USD) * 100;
        const promedio = (USD + USDT) / 2;
        const diff = USDT - USD;
        document.getElementById("kpi-brecha").textContent = `${brecha.toFixed(2)} %`;
        document.getElementById("kpi-promedio").textContent = `${promedio.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Bs`;
        document.getElementById("kpi-diff").textContent = `+${diff.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} Bs`;
    }
}

function cambiarRango(dias, btn) {
    rangoDias = dias;
    document.querySelectorAll(".range-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    renderizarGraficas();
}

function renderizarGraficas() {
    const styles = getComputedStyle(document.documentElement);
    const textColor = styles.getPropertyValue("--text-secondary").trim();
    const gridColor = styles.getPropertyValue("--border-color").trim();
    const cobalt = styles.getPropertyValue("--accent-cobalt").trim();
    const cyan = styles.getPropertyValue("--accent-cyan").trim();
    const emerald = styles.getPropertyValue("--accent-emerald").trim();

    const serieActual = historicoCache[monedaHistorico];
    const infoMoneda = MONEDAS_HIST_META[monedaHistorico];
    const lineColor = styles.getPropertyValue(infoMoneda.colorVar).trim();

    if (Array.isArray(serieActual) && serieActual.length > 0) {
        const slice = serieActual.slice(-rangoDias);
        const labels = slice.map(d => d.fecha.slice(5));
        const values = slice.map(d => d.valor ?? d.usd);

        if (lineChartInst) lineChartInst.destroy();
        const ctxLine = document.getElementById("lineChart").getContext("2d");
        lineChartInst = new Chart(ctxLine, {
            type: "line",
            data: {
                labels,
                datasets: [{
                    label: `${infoMoneda.nombre} (Bs.)`,
                    data: values,
                    borderColor: lineColor,
                    backgroundColor: lineColor + "22",
                    borderWidth: 2.5,
                    pointRadius: 3,
                    pointHoverRadius: 6,
                    fill: true,
                    tension: 0.3
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { ticks: { color: textColor, font: { size: 10 }, maxRotation: 45 }, grid: { display: false } },
                    y: { ticks: { color: textColor, font: { size: 10 } }, grid: { color: gridColor } }
                }
            }
        });
    }

    if (barChartInst) barChartInst.destroy();
    const ctxBar = document.getElementById("barChart").getContext("2d");
    barChartInst = new Chart(ctxBar, {
        type: "bar",
        data: {
            labels: ["USD BCV", "EUR BCV", "USDT P2P"],
            datasets: [{
                label: "Bolívares (Bs.)",
                data: [tasasActuales.USD, tasasActuales.EUR, tasasActuales.USDT],
                backgroundColor: [cobalt, cyan, emerald],
                borderRadius: 8
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
                x: { ticks: { color: textColor, font: { size: 10 } }, grid: { display: false } },
                y: { ticks: { color: textColor, font: { size: 10 } }, grid: { color: gridColor } }
            }
        }
    });
}

function renderizarTabla() {
    const serieActual = historicoCache[monedaHistorico];
    if (!Array.isArray(serieActual)) return;

    const filtro = document.getElementById("filtro-fecha").value.trim().toLowerCase();
    const tbody = document.getElementById("tabla-historico-body");
    const lista = [...serieActual].reverse().filter(d => d.fecha.toLowerCase().includes(filtro));

    if (lista.length === 0) {
        tbody.innerHTML = `<tr><td colspan="3" style="text-align:center; color:var(--text-secondary);">Sin resultados para esa fecha.</td></tr>`;
        return;
    }

    tbody.innerHTML = lista.map(d => {
        const monto = d.valor ?? d.usd;
        let varHtml = `<span class="badge-flat">0.00%</span>`;
        if (d.variacion > 0) varHtml = `<span class="badge-up">▲ +${d.variacion.toFixed(2)}%</span>`;
        else if (d.variacion < 0) varHtml = `<span class="badge-down">▼ ${d.variacion.toFixed(2)}%</span>`;

        return `<tr>
            <td><strong>${d.fecha}</strong></td>
            <td>${monto.toLocaleString("es-VE", { minimumFractionDigits: 4, maximumFractionDigits: 4 })} Bs</td>
            <td>${varHtml}</td>
        </tr>`;
    }).join("");
}

function calcularManual() {
    const monto = parseFloat(document.getElementById("calc-monto").value) || 0;
    const origen = document.getElementById("calc-origen").value;
    const destino = document.getElementById("calc-destino").value;
    if (!tasasActuales[origen] || !tasasActuales[destino]) return;

    const res = (monto * tasasActuales[origen]) / tasasActuales[destino];
    document.getElementById("calc-formula").textContent = `${monto} ${origen} equivalen a:`;
    document.getElementById("calc-output").textContent = `${res.toLocaleString("es-VE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${destino}`;
}

function formatearTexto(texto) {
    let safe = texto.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    safe = safe.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
    safe = safe.replace(/`(.*?)`/g, "<code>$1</code>");
    safe = safe.replace(/^\s*[-*]\s+(.*)$/gm, "<li>$1</li>");
    safe = safe.replace(/(<li>.*<\/li>)/gs, "<ul>$1</ul>");
    safe = safe.replace(/\n/g, "<br>");
    return safe;
}

function crearBotonCopiar(texto) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "copy-btn";
    const esIngles = typeof idiomaActual !== "undefined" && idiomaActual === "en";
    btn.title = esIngles ? "Copy message" : "Copiar mensaje";
    btn.innerHTML = "📋";

    btn.onclick = async () => {
        try {
            await navigator.clipboard.writeText(texto);
        } catch {
            const temp = document.createElement("textarea");
            temp.value = texto;
            document.body.appendChild(temp);
            temp.select();
            document.execCommand("copy");
            document.body.removeChild(temp);
        }

        btn.innerHTML = "✅";
        btn.classList.add("copiado");
        setTimeout(() => {
            btn.innerHTML = "📋";
            btn.classList.remove("copiado");
        }, 1500);
    };

    return btn;
}

function actualizarEstadoEnvio(cargando) {
    if (!sendBtn) return;
    if (cargando) {
        sendBtn.innerHTML = "⏹";
        sendBtn.title = "Detener consulta";
        sendBtn.classList.add("deteniendo");
        inputEl.disabled = true;
    } else {
        sendBtn.innerHTML = SEND_BTN_HTML_ORIGINAL;
        sendBtn.title = "Enviar";
        sendBtn.classList.remove("deteniendo");
        inputEl.disabled = false;
        inputEl.focus();
    }
}

function agregarMensajeUI(role, texto, id = null, imgDataUrl = null) {
    const div = document.createElement("div");
    div.className = `message ${role}`;
    if (id) div.id = id;

    if (role === "model") {
        const avatar = document.createElement("div");
        avatar.className = "avatar";
        avatar.title = "Mónica";
        avatar.textContent = "M";
        div.appendChild(avatar);
    }

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    const imgHtml = imgDataUrl ? `<img class="chat-img-thumb" src="${imgDataUrl}" alt="Billete enviado">` : "";
    const textHtml = texto ? formatearTexto(texto) : "<em>Imagen de billete adjuntada</em>";
    bubble.innerHTML = `${imgHtml}${textHtml}`;

    if (!id && texto) {
        bubble.appendChild(crearBotonCopiar(texto));
    }

    div.appendChild(bubble);
    chatBox.appendChild(div);
    chatBox.scrollTop = chatBox.scrollHeight;
}

async function enviarMensaje() {
    if (controladorConsulta) {
        controladorConsulta.abort();
        return;
    }

    if (escuchando && reconocimiento) {
        try { reconocimiento.stop(); } catch (e) {}
    }

    const texto = inputEl.value.trim();
    if (!texto && !imagenPendiente) return;

    chatView.classList.remove("is-empty");
    inputEl.value = "";

    const imgActual = imagenPendiente;
    limpiarImagen();

    agregarMensajeUI("user", texto, null, imgActual ? imgActual.dataUrl : null);

    const payloadHistorial = [
        ...historial,
        {
            role: "user",
            text: texto,
            image: imgActual ? { data: imgActual.base64, mime_type: imgActual.mime_type } : null
        }
    ];

    historial.push({ role: "user", text: texto || "[Imagen de billete adjuntada]" });

    const loadingId = "loading-" + Date.now();
    agregarMensajeUI("model", imgActual ? "Mónica está analizando el billete..." : "Mónica está consultando las tasas...", loadingId);

    controladorConsulta = new AbortController();
    actualizarEstadoEnvio(true);

    try {
        const res = await fetch("/api/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ historial: payloadHistorial }),
            signal: controladorConsulta.signal
        });
        const data = await res.json();
        const respuesta = data.respuesta || "No pude generar una respuesta.";

        document.getElementById(loadingId)?.remove();
        historial.push({ role: "model", text: respuesta });
        agregarMensajeUI("model", respuesta);
    } catch (err) {
        document.getElementById(loadingId)?.remove();
        historial.pop();

        if (err.name === "AbortError") {
            agregarMensajeUI("model", "⏹ Consulta detenida.", "abort-" + Date.now());
        } else {
            agregarMensajeUI("model", "Error de conexión con el servidor.", "err-" + Date.now());
        }
    } finally {
        controladorConsulta = null;
        actualizarEstadoEnvio(false);
    }
}

inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") enviarMensaje(); });

const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const PLACEHOLDER_DEFAULT = "Pregúntale a Mónica o adjunta un billete...";
let reconocimiento = null;
let escuchando = false;

if (SpeechRecognition) {
    reconocimiento = new SpeechRecognition();
    reconocimiento.lang = "es-VE";
    reconocimiento.continuous = false;
    reconocimiento.interimResults = true;

    reconocimiento.onstart = () => {
        escuchando = true;
        const btnMic = document.getElementById("btn-mic");
        if (btnMic) btnMic.classList.add("escuchando");
        inputEl.placeholder = "Escuchando...";
    };

    reconocimiento.onresult = (event) => {
        let transcripcion = "";
        let esFinal = false;
        for (let i = 0; i < event.results.length; i++) {
            transcripcion += event.results[i][0].transcript;
            if (event.results[i].isFinal) esFinal = true;
        }
        inputEl.value = transcripcion;

        if (esFinal && transcripcion.trim()) {
            try { reconocimiento.stop(); } catch (e) {}
            enviarMensaje();
        }
    };

    reconocimiento.onerror = (event) => {
        detenerVoz();
        if (event.error === "not-allowed") {
            inputEl.placeholder = "Permiso de micrófono denegado";
            setTimeout(() => { inputEl.placeholder = PLACEHOLDER_DEFAULT; }, 2500);
        }
    };

    reconocimiento.onend = () => {
        detenerVoz();
    };
} else {
    const btnMic = document.getElementById("btn-mic");
    if (btnMic) btnMic.style.display = "none";
}

function alternarVoz() {
    if (!reconocimiento) return;
    if (escuchando) {
        try { reconocimiento.stop(); } catch (e) {}
    } else {
        inputEl.value = "";
        try { reconocimiento.start(); } catch (e) {}
    }
}

function detenerVoz() {
    escuchando = false;
    const btnMic = document.getElementById("btn-mic");
    if (btnMic) btnMic.classList.remove("escuchando");
    inputEl.placeholder = PLACEHOLDER_DEFAULT;
}

if (window.innerWidth <= 820) cerrarSidebarMovil();
cargarTasas();