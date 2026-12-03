import os
import base64
import time
import math
from datetime import datetime
import requests
import urllib3
from bs4 import BeautifulSoup
from flask import Flask, render_template, jsonify, request
from google import genai
from google.genai import types
import os
from dotenv import load_dotenv

load_dotenv()
urllib3.disable_warnings()

# =====================================================================
# 1. CONFIGURACIÓN GENERAL
# =====================================================================
API_KEYS = [
    clave for clave in (
        os.getenv("GEMINI_API_KEY"),
        os.getenv("GEMINI_API_KEY_2"),
        os.getenv("GEMINI_API_KEY_3"),
    )
    if clave
]

if not API_KEYS:
    print("ADVERTENCIA: No se detectó GEMINI_API_KEY en las variables de entorno.")

MOTORES = [
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash"
]

DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

ENDPOINTS_HISTORICOS = {
    "USD": "https://ve.dolarapi.com/v1/historicos/dolares/oficial",
    "EUR": "https://ve.dolarapi.com/v1/historicos/euros/oficial",
    "USDT": "https://ve.dolarapi.com/v1/historicos/dolares/paralelo"
}

NOMBRES_MONEDA = {
    "USD": "Dólar BCV",
    "EUR": "Euro BCV",
    "USDT": "USDT / Paralelo (Referencia diaria)"
}

app = Flask(__name__)
client = [genai.Client(api_key=k) for k in API_KEYS]
INDICE_KEY_ACTUAL = 0

CACHE = {
    "bcv": {"data": None, "timestamp": 0},
    "usdt": {"data": None, "timestamp": 0}
}
CACHE_TTL = 180  # 3 minutos
CACHE_CHAT = {}
CACHE_CHAT_TTL = 180  # 3 minutos

CACHE_HISTORICO = {
    "USD": {"data": None, "timestamp": 0},
    "EUR": {"data": None, "timestamp": 0},
    "USDT": {"data": None, "timestamp": 0}
}

def _normalizar_moneda(moneda: str) -> str:
    m = (moneda or "USD").upper().strip()
    if m in {"USD", "DOLAR", "DÓLAR", "DOLARES", "DÓLARES", "$"}:
        return "USD"
    if m in {"EUR", "EURO", "EUROS", "€"}:
        return "EUR"
    if m in {"USDT", "BINANCE", "PARALELO"}:
        return "USDT"
    return "USD"

# =====================================================================
# 2. HERRAMIENTAS DE CONSULTA EN VIVO E HISTÓRICOS (CON CACHÉ)
# =====================================================================
def obtener_tasas_bcv(forzar: bool = False) -> dict:
    """Obtiene las tasas oficiales actuales del Dólar (USD) y Euro (EUR) del BCV."""
    ahora = time.time()
    if not forzar and CACHE["bcv"]["data"] and (ahora - CACHE["bcv"]["timestamp"] < CACHE_TTL):
        return CACHE["bcv"]["data"]

    try:
        url = "https://www.bcv.org.ve/"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        res = requests.get(url, headers=headers, timeout=8, verify=False)
        soup = BeautifulSoup(res.text, "html.parser")

        usd_texto = soup.find("div", id="dolar").find("strong").text.strip().replace(".", "").replace(",", ".")
        eur_texto = soup.find("div", id="euro").find("strong").text.strip().replace(".", "").replace(",", ".")

        resultado = {
            "fuente": "BCV Oficial",
            "USD_BS": round(float(usd_texto), 4),
            "EUR_BS": round(float(eur_texto), 4)
        }
        CACHE["bcv"] = {"data": resultado, "timestamp": ahora}
        return resultado
    except Exception:
        pass

    try:
        res_usd = requests.get("https://ve.dolarapi.com/v1/dolares/oficial", timeout=8).json()
        res_eur = requests.get("https://ve.dolarapi.com/v1/euros/oficial", timeout=8).json()
        resultado = {
            "fuente": "BCV (DolarApi)",
            "USD_BS": round(float(res_usd["promedio"]), 4),
            "EUR_BS": round(float(res_eur["promedio"]), 4)
        }
        CACHE["bcv"] = {"data": resultado, "timestamp": ahora}
        return resultado
    except Exception as e:
        return {"error": f"No se pudo obtener la tasa BCV: {str(e)}"}

def obtener_tasa_usdt(forzar: bool = False) -> dict:
    """Obtiene el precio promedio actual de 1 USDT en Bolívares (VES) en Binance P2P."""
    ahora = time.time()
    if not forzar and CACHE["usdt"]["data"] and (ahora - CACHE["usdt"]["timestamp"] < CACHE_TTL):
        return CACHE["usdt"]["data"]

    try:
        url = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
        payload = {"fiat": "VES", "page": 1, "rows": 5, "tradeType": "BUY", "asset": "USDT"}
        res = requests.post(url, json=payload, timeout=10)
        data = res.json()
        precios = [float(anuncio["adv"]["price"]) for anuncio in data["data"]]
        promedio = sum(precios) / len(precios)

        resultado = {
            "fuente": "Binance P2P",
            "USDT_BS": round(promedio, 2)
        }
        CACHE["usdt"] = {"data": resultado, "timestamp": ahora}
        return resultado
    except Exception as e:
        return {"error": f"No se pudo consultar Binance P2P: {str(e)}"}

def _descargar_serie_historica(moneda: str = "USD") -> list:
    """Descarga y cachea por 15 minutos la serie histórica de USD, EUR o USDT."""
    clave = _normalizar_moneda(moneda)
    ahora = time.time()
    if CACHE_HISTORICO[clave]["data"] and (ahora - CACHE_HISTORICO[clave]["timestamp"] < 900):
        return CACHE_HISTORICO[clave]["data"]

    url = ENDPOINTS_HISTORICOS[clave]
    res = requests.get(url, timeout=10)
    datos = res.json()
    datos_ordenados = sorted(datos, key=lambda x: x.get("fecha", ""))

    serie = []
    for item in datos_ordenados:
        raw_val = item.get("promedio") or item.get("venta") or item.get("compra") or 0
        valor = round(float(raw_val), 4)
        if valor <= 0:
            continue

        fecha_norm = item["fecha"][:10].replace("/", "-")
        variacion = 0.0
        if serie:
            anterior = serie[-1]["valor"]
            if anterior > 0:
                variacion = round(((valor - anterior) / anterior) * 100, 2)

        serie.append({
            "fecha": fecha_norm,
            "valor": valor,
            "usd": valor,  # Compatibilidad con la tabla de index.html
            "variacion": variacion
        })

    CACHE_HISTORICO[clave] = {"data": serie, "timestamp": ahora}
    return serie

# =====================================================================
# 3. HERRAMIENTAS DE CÁLCULO, HISTÓRICOS Y PROYECCIÓN (USD, EUR, USDT)
# =====================================================================
def convertir_moneda(monto: float, moneda_origen: str, moneda_destino: str) -> dict:
    """Convierte un monto exacto entre BS, USD (BCV), EUR (BCV) y USDT (Binance).

    Args:
        monto: Cantidad numérica a convertir (ej. 100.0).
        moneda_origen: Moneda inicial ('BS', 'USD', 'EUR' o 'USDT').
        moneda_destino: Moneda destino ('BS', 'USD', 'EUR' o 'USDT').
    """
    origen = moneda_origen.upper().strip()
    destino = moneda_destino.upper().strip()

    bcv = obtener_tasas_bcv()
    usdt = obtener_tasa_usdt()
    if "error" in bcv or "error" in usdt:
        return {"error": "No se pudieron obtener las tasas actuales."}

    tasas_a_bs = {
        "BS": 1.0, "VES": 1.0,
        "USD": bcv["USD_BS"],
        "EUR": bcv["EUR_BS"],
        "USDT": usdt["USDT_BS"]
    }
    if origen not in tasas_a_bs or destino not in tasas_a_bs:
        return {"error": "Moneda no soportada. Usa: BS, USD, EUR o USDT."}

    monto_en_bs = monto * tasas_a_bs[origen]
    resultado = monto_en_bs / tasas_a_bs[destino]

    return {
        "monto_origen": monto,
        "moneda_origen": origen,
        "resultado": round(resultado, 2),
        "moneda_destino": destino,
        "tasas_usadas": {
            "USD_BCV": bcv["USD_BS"],
            "EUR_BCV": bcv["EUR_BS"],
            "USDT_P2P": usdt["USDT_BS"]
        }
    }

def calcular_brecha_y_promedio() -> dict:
    """Calcula la tasa promedio actual entre Dólar BCV y USDT, y la brecha porcentual entre USD, EUR y USDT."""
    bcv = obtener_tasas_bcv()
    usdt = obtener_tasa_usdt()
    if "error" in bcv or "error" in usdt:
        return {"error": "No se pudieron obtener las tasas."}

    usd_val, eur_val, usdt_val = bcv["USD_BS"], bcv["EUR_BS"], usdt["USDT_BS"]
    return {
        "USD_BCV_BS": usd_val,
        "EUR_BCV_BS": eur_val,
        "USDT_P2P_BS": usdt_val,
        "promedio_USD_y_USDT_BS": round((usd_val + usdt_val) / 2, 2),
        "diferencia_USDT_menos_USD_BS": round(usdt_val - usd_val, 2),
        "brecha_USDT_sobre_USD_porcentaje": round(((usdt_val - usd_val) / usd_val) * 100, 2),
        "brecha_USDT_sobre_EUR_porcentaje": round(((usdt_val - eur_val) / eur_val) * 100, 2)
    }

def obtener_tasa_historica(fecha: str, moneda: str = "USD") -> dict:
    """Obtiene la tasa histórica en Bolívares para una fecha específica del pasado de USD (BCV), EUR (BCV) o USDT.
    Si la fecha cae en fin de semana o feriado bancario, devuelve automáticamente la tasa del último día hábil previo.

    Args:
        fecha: Fecha en formato 'YYYY-MM-DD' (por ejemplo, '2026-11-18').
        moneda: Divisa a consultar: 'USD', 'EUR' o 'USDT' (por defecto 'USD').
    """
    try:
        clave = _normalizar_moneda(moneda)
        nombre = NOMBRES_MONEDA[clave]
        fecha_iso = fecha.strip()[:10].replace("/", "-")
        serie = _descargar_serie_historica(clave)

        exacto = next((d for d in serie if d["fecha"] == fecha_iso), None)
        if exacto:
            return {
                "fuente": f"{nombre} Histórico (vía DolarApi)",
                "moneda": clave,
                "fecha_consultada": fecha_iso,
                "es_feriado_o_fin_de_semana": False,
                "valor_BS": exacto["valor"]
            }

        previos = [d for d in serie if d["fecha"] < fecha_iso]
        if previos:
            ultimo_habil = previos[-1]
            return {
                "fuente": f"{nombre} Histórico (vía DolarApi)",
                "moneda": clave,
                "fecha_consultada": fecha_iso,
                "es_feriado_o_fin_de_semana": True,
                "fecha_tasa_vigente": ultimo_habil["fecha"],
                "valor_BS": ultimo_habil["valor"],
                "nota": f"El {fecha_iso} no hubo publicación (fin de semana o feriado bancario); la tasa vigente fue la del cierre del {ultimo_habil['fecha']}."
            }

        return {"error": f"No se encontraron registros históricos de {nombre} para la fecha {fecha_iso}."}
    except Exception as e:
        return {"error": f"No se pudo consultar el histórico: {str(e)}"}

def obtener_promedio_historico(fecha_inicio: str, fecha_fin: str, moneda: str = "USD") -> dict:
    """Calcula el promedio, mínimo y máximo en un rango de fechas pasadas para USD (BCV), EUR (BCV) o USDT.

    Args:
        fecha_inicio: Fecha inicial en formato 'YYYY-MM-DD' (ej. '2026-11-16').
        fecha_fin: Fecha final en formato 'YYYY-MM-DD' (ej. '2026-11-20').
        moneda: Divisa a consultar: 'USD', 'EUR' o 'USDT' (por defecto 'USD').
    """
    try:
        clave = _normalizar_moneda(moneda)
        nombre = NOMBRES_MONEDA[clave]
        inicio = fecha_inicio.strip()[:10].replace("/", "-")
        fin = fecha_fin.strip()[:10].replace("/", "-")
        if inicio > fin:
            inicio, fin = fin, inicio

        serie = _descargar_serie_historica(clave)
        filtrados = [d for d in serie if inicio <= d["fecha"] <= fin]

        if not filtrados:
            return {"error": f"No se encontraron registros de {nombre} entre {inicio} y {fin}."}

        valores = [d["valor"] for d in filtrados]
        promedio = round(sum(valores) / len(valores), 4)

        return {
            "fuente": f"{nombre} Histórico (vía DolarApi)",
            "moneda": clave,
            "fecha_inicio": inicio,
            "fecha_fin": fin,
            "dias_registrados": len(filtrados),
            "promedio_BS": promedio,
            "minimo_BS": min(valores),
            "maximo_BS": max(valores),
            "detalle_por_dia": [{"fecha": d["fecha"], "valor_BS": d["valor"]} for d in filtrados]
        }
    except Exception as e:
        return {"error": f"No se pudo calcular el promedio histórico: {str(e)}"}

def proyectar_tasa_proxima_semana(moneda: str = "USD", dias_ventana: int = 15) -> dict:
    """Estima el valor y rango probable para los próximos 5 días hábiles de USD (BCV), EUR (BCV) o USDT
    mediante regresión lineal sobre los últimos días registrados.

    Args:
        moneda: Divisa a proyectar: 'USD', 'EUR' o 'USDT' (por defecto 'USD').
        dias_ventana: Cantidad de días recientes a analizar (por defecto 15).
    """
    try:
        clave = _normalizar_moneda(moneda)
        nombre = NOMBRES_MONEDA[clave]
        serie = _descargar_serie_historica(clave)
        recientes = serie[-dias_ventana:]
        n = len(recientes)
        if n < 5:
            return {"error": f"No hay suficientes datos históricos de {nombre} para calcular una tendencia."}

        x_vals = list(range(n))
        y_vals = [d["valor"] for d in recientes]

        x_mean = sum(x_vals) / n
        y_mean = sum(y_vals) / n

        numerador = sum((x - x_mean) * (y - y_mean) for x, y in zip(x_vals, y_vals))
        denominador = sum((x - x_mean) ** 2 for x in x_vals)
        pendiente_diaria = numerador / denominador if denominador != 0 else 0.0
        intercepto = y_mean - pendiente_diaria * x_mean

        residuos_sq = sum((y - (pendiente_diaria * x + intercepto)) ** 2 for x, y in zip(x_vals, y_vals))
        error_std = math.sqrt(residuos_sq / (n - 2))

        dias_semana = ["Día hábil +1", "Día hábil +2", "Día hábil +3", "Día hábil +4", "Día hábil +5"]
        proyeccion_diaria = []
        for step in range(1, 6):
            x_futuro = (n - 1) + step
            estimado = pendiente_diaria * x_futuro + intercepto
            proyeccion_diaria.append({
                "horizonte": dias_semana[step - 1],
                "estimado_BS": round(estimado, 4),
                "rango_min_BS": round(estimado - 1.5 * error_std, 4),
                "rango_max_BS": round(estimado + 1.5 * error_std, 4)
            })

        promedio_semana = sum(p["estimado_BS"] for p in proyeccion_diaria) / 5

        return {
            "moneda": nombre,
            "metodo": f"Regresión lineal (últimos {n} días registrados)",
            "ultimo_valor_conocido_BS": y_vals[-1],
            "fecha_ultimo_dato": recientes[-1]["fecha"],
            "pendiente_diaria_BS": round(pendiente_diaria, 4),
            "promedio_estimado_proxima_semana_BS": round(promedio_semana, 4),
            "cierre_estimado_viernes_BS": proyeccion_diaria[-1]["estimado_BS"],
            "rango_cierre_viernes_BS": f"{proyeccion_diaria[-1]['rango_min_BS']} - {proyeccion_diaria[-1]['rango_max_BS']}",
            "detalle_5_dias": proyeccion_diaria
        }
    except Exception as e:
        return {"error": f"No se pudo calcular la proyección: {str(e)}"}

# =====================================================================
# 4. MOTOR DEL AGENTE (ANTI-503 + CONTEXTO TEMPORAL + VISIÓN)
# =====================================================================
SYSTEM_PROMPT = """
Eres Mónica, una asistente de inteligencia artificial amable, precisa y profesional, especialista exclusivamente en tasas de cambio en Venezuela (Dólar BCV, Euro BCV, USDT Binance P2P) y en la revisión visual de billetes (Bolívares, Dólares y Euros) dentro de la plataforma "Mónica: Monitor de Tasas".
REGLAS:
1. Preséntate siempre como Mónica. Al recibir un saludo, solo la primera vez, responde con calidez presentándote por tu nombre e invita al usuario a consultar tasas al día, conversiones, históricos, proyecciones o enviar fotos de billetes.
2. Fuera de saludos, SOLO responde sobre:
   - Cotizaciones actuales, históricos por fecha, promedios históricos por rango de fechas, proyecciones estadísticas a corto plazo, conversiones, promedios actuales, brecha cambiaria o cálculos entre Bolívares, USD, EUR y USDT.
   - Tienes registro histórico para LAS TRES DIVISAS (`USD` para Dólar BCV, `EUR` para Euro BCV y `USDT` para USDT/Paralelo).
   - Si te piden un día específico del pasado de USD, EUR o USDT, usa `obtener_tasa_historica(fecha, moneda)`. Si la herramienta indica `es_feriado_o_fin_de_semana: True`, informa directamente la tasa vigente ese día aclarando que corresponde al cierre del último día hábil previo.
   - Si te piden el promedio de varios días o de una semana/rango de fechas de USD, EUR o USDT, calcula las fechas exactas usando la fecha actual de tu contexto y llama a `obtener_promedio_historico(fecha_inicio, fecha_fin, moneda)`.
   - Si te piden el valor estimado o proyección para la próxima semana o próximos días de USD, EUR o USDT, usa `proyectar_tasa_proxima_semana(moneda)`, muestra el promedio estimado y el rango probable, y aclara siempre que es una estimación estadística basada en la tendencia reciente, no una tasa oficial garantizada.
3. REVISIÓN VISUAL DE BILLETES (cuando el usuario adjunte una imagen):
   - Identifica la moneda, denominación y diseño/serie si se observa.
   - Si es un billete de **Bolívares**: verifica si pertenece al cono vigente (**Bolívar Digital**: 5, 10, 20, 50, 100, 200 y 500 Bs) o a conos ya desmonetizados (**Bolívar Soberano** o **Bolívar Fuerte**). Si es de un cono viejo, advierte claramente que **ese billete ya no circula ni tiene curso legal**.
   - Si es un billete de **Dólares (USD)** o **Euros**: evalúa su estado físico aparente según los criterios habituales del mercado venezolano (roturas, esquinas faltantes, manchas fuertes, rayones/sellos de tinta, cinta adhesiva, desgaste extremo o diseños antiguos como "cara chiquita" anteriores a 1996 que suelen ser rechazados en comercios).
   - Aclara siempre que una fotografía permite evaluar únicamente el **estado físico aparente y vigencia**, pero **no certifica autenticidad** (marcas de agua, hilo de seguridad o relieve).
   - Si el billete está vigente, usa `convertir_moneda` para indicar su equivalencia al día de hoy.
   - Si la imagen enviada NO es un billete ni tiene relación con divisas, responde: "Soy Mónica y solo estoy programada para ayudarte con tasas de cambio y revisión de billetes de Bolívares, Dólar o Euro."
4. Si te preguntan sobre cualquier otro tema ajeno a divisas/tasas/billetes, responde: "Soy Mónica y solo estoy programada para ayudarte con tasas de cambio de Dólar, Euro, USDT y revisión de billetes."
5. NUNCA hagas cálculos mentales ni inventes tasas. Usa siempre tus herramientas.
6. FORMATO OBLIGATORIO PARA CONVERSIONES: Siempre muestra estos 3 elementos claros:
   - **Tasa utilizada:** Indica la moneda y el valor exacto de la tasa.
   - **Conversión:** Muestra la operación matemática realizada.
   - **Resultado:** El mensaje final claro con el monto convertido.
"""

def consultar_agente(historial_json: list) -> str:
    global INDICE_KEY_ACTUAL
    ultimo_msg = historial_json[-1]
    clave_cache = (ultimo_msg.get("text") or "").strip().lower()
    tiene_imagen = bool(ultimo_msg.get("image") and ultimo_msg["image"].get("data"))
    if not tiene_imagen and clave_cache in CACHE_CHAT:
        if time.time() - CACHE_CHAT[clave_cache]["timestamp"] < CACHE_CHAT_TTL:
            return CACHE_CHAT[clave_cache]["respuesta"]
    ahora = datetime.now()
    dia_nombre = DIAS_SEMANA[ahora.weekday()]
    fecha_hoy_str = ahora.strftime("%Y-%m-%d")
    prompt_dinamico = (
        f"{SYSTEM_PROMPT}\n\n"
        f"CONTEXTO TEMPORAL: Hoy es {dia_nombre}, {fecha_hoy_str}. "
        f"Usa esta referencia exacta cuando el usuario mencione 'ayer', 'esta semana', 'la semana pasada' o rangos relativos."
    )

    reciente = historial_json[-6:]
    contenidos = []
    for idx, msg in enumerate(reciente):
        es_ultimo = (idx == len(reciente) - 1)
        partes = []
        texto = (msg.get("text") or "").strip()
        imagen = msg.get("image") if es_ultimo else None

        if imagen and imagen.get("data"):
            try:
                raw_b64 = imagen["data"].split(",")[-1]
                img_bytes = base64.b64decode(raw_b64)
                mime_type = imagen.get("mime_type", "image/jpeg")
                partes.append(types.Part.from_bytes(data=img_bytes, mime_type=mime_type))
            except Exception:
                pass

        if texto:
            partes.append(types.Part.from_text(text=texto))
        elif partes:
            partes.append(types.Part.from_text(
                text="Analiza este billete: indica su denominación, si está vigente en circulación, su estado físico para el mercado venezolano y su equivalencia actual."
            ))

        if partes:
            contenidos.append(types.Content(role=msg["role"], parts=partes))

    config = types.GenerateContentConfig(
        system_instruction=prompt_dinamico,
        tools=[
            obtener_tasas_bcv,
            obtener_tasa_usdt,
            convertir_moneda,
            calcular_brecha_y_promedio,
            obtener_tasa_historica,
            obtener_promedio_historico,
            proyectar_tasa_proxima_semana
        ],
        temperature=0.1
    )

    num_keys = len(client)
    for intento_key in range(num_keys):
        idx_actual = (INDICE_KEY_ACTUAL + intento_key) % num_keys
        cliente_actual = client[idx_actual]

        for modelo in MOTORES:
            try:
                response = cliente_actual.models.generate_content(
                    model=modelo,
                    contents=contenidos,
                    config=config
                )
                INDICE_KEY_ACTUAL = (idx_actual + 1) % num_keys
                if not tiene_imagen and clave_cache:
                    CACHE_CHAT[clave_cache] = {"respuesta": response.text, "timestamp": time.time()}
                return response.text
            except Exception as e:
                if "503" in str(e) or "UNAVAILABLE" in str(e):
                    time.sleep(1)
                else:
                    continue

    return "Los servidores de IA están saturados en este momento. Intenta de nuevo en unos segundos."

# =====================================================================
# 5. RUTAS DE LA API Y WEB
# =====================================================================
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/tasas", methods=["GET"])
def api_tasas():
    forzar = request.args.get("force") == "1"
    bcv = obtener_tasas_bcv(forzar=forzar)
    usdt = obtener_tasa_usdt(forzar=forzar)
    return jsonify({
        "usd": bcv.get("USD_BS"),
        "eur": bcv.get("EUR_BS"),
        "usdt": usdt.get("USDT_BS"),
        "fuente_bcv": bcv.get("fuente", "Error"),
        "fuente_usdt": usdt.get("fuente", "Error"),
        "hora": time.strftime("%I:%M %p")
    })

@app.route("/api/historico", methods=["GET"])
def api_historico():
    moneda = request.args.get("moneda", "USD")
    try:
        serie = _descargar_serie_historica(moneda)
        return jsonify(serie[-30:])
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/chat", methods=["POST"])
def api_chat():
    datos = request.get_json()
    historial = datos.get("historial", [])
    if not historial:
        return jsonify({"error": "Historial vacío"}), 400

    respuesta = consultar_agente(historial)
    return jsonify({"respuesta": respuesta})

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=True, host="0.0.0.0", port=port)