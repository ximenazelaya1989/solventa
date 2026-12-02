"""EXP-014 - Panel en vivo de la corrida (para verla y grabarla).

Lo lanza ejecutar_corrida.sh. Solo LEE archivos y endpoints de estado: no cambia nada
de lo que se mide. Redibuja la pantalla cada segundo con:
  - hora real, fase actual, barra de progreso y tiempo de la fase
  - estado en vivo (Open Finance, circuito, cotizaciones OK, p95, lag, tareas)
  - proxima intervencion con cuenta regresiva (y aviso grande 30 s antes)
  - bitacora de las marcas ya ocurridas

    python3 progreso.py resultados/c2
"""
import csv
import os
import sys
import time
from datetime import datetime

from comun import COTIZACION_URL, get_json

OUT = sys.argv[1]
T_NORMAL = int(os.environ.get("T_NORMAL", 600))
T_FALLA = int(os.environ.get("T_FALLA", 1800))
T_BROKER = int(os.environ.get("T_BROKER", 600))
T_REPLICA = int(os.environ.get("T_REPLICA", 1200))
T_RECUP = int(os.environ.get("T_RECUP", 600))
CORRIDA = os.environ.get("CORRIDA", "?")
MODO = os.environ.get("MODO", "vista")

R, B, VERDE, ROJO, AMARILLO, CIAN = "\033[0m", "\033[1m", "\033[32m", "\033[31m", "\033[33m", "\033[36m"
NOMBRES = {
    "precarga_lista": "Precarga lista (10.000 clientes en la vista)",
    "carga_inicio": "Inicia la carga: 50 cotizaciones/s",
    "falla_inicio": "Inicia la fase de FALLA",
    "open_finance_apagado": "Open Finance APAGADO (ECS desired=0)",
    "open_finance_caido": "Open Finance ya no responde",
    "broker_reinicio": "Reiniciando broker kafka2",
    "broker_reiniciado": "Broker kafka2 de vuelta",
    "replica_detenida": "Replica de Cotizacion DETENIDA",
    "falla_fin": "Fin de la fase de falla",
    "open_finance_restaurado": "Open Finance RESTAURADO",
    "recalculo_inicio": "Recalculando perfiles (frescura)",
    "recalculo_fin": "Recalculos terminados",
    "carga_fin": "Fin de la carga",
    "duplicados_reinyectados": "Duplicados reinyectados",
    "evidencias": "Evidencias recolectadas: analizando...",
}


def marcas():
    m = {}
    try:
        with open(f"{OUT}/eventos.csv") as f:
            for fila in csv.DictReader(f):
                m[fila["evento"]] = int(fila["ts_ms"]) / 1000
    except Exception:
        pass
    return m


class K6:
    """Lee k6.csv de forma incremental (solo las lineas nuevas)."""

    def __init__(self):
        self.pos, self.idx, self.ok, self.mal = 0, None, 0, 0
        self.dur = []  # (ts, ms) de los ultimos 30 s

    def leer(self):
        try:
            with open(f"{OUT}/k6.csv") as f:
                f.seek(self.pos)
                for linea in f:
                    if not linea.endswith("\n"):
                        break
                    self.pos += len(linea.encode())
                    c = linea.rstrip("\n").split(",")
                    if self.idx is None:
                        self.idx = {n: i for i, n in enumerate(c)}
                        continue
                    nombre = c[self.idx["metric_name"]]
                    if nombre == "http_reqs":
                        if c[self.idx["status"]] == "201":
                            self.ok += 1
                        else:
                            self.mal += 1
                    elif nombre == "http_req_duration":
                        self.dur.append((float(c[self.idx["timestamp"]]), float(c[self.idx["metric_value"]])))
        except FileNotFoundError:
            pass
        corte = time.time() - 30
        self.dur = [d for d in self.dur if d[0] >= corte]

    def p95(self):
        v = sorted(d[1] for d in self.dur)
        return v[int(len(v) * 0.95) - 1] if len(v) >= 20 else None


def ultimo_monitor():
    try:
        with open(f"{OUT}/monitor.csv") as f:
            filas = f.read().strip().splitlines()
        if len(filas) > 1:
            return dict(zip(filas[0].split(","), filas[-1].split(",")))
    except Exception:
        pass
    return {}


def barra(frac, ancho=30):
    frac = max(0.0, min(1.0, frac))
    n = int(frac * ancho)
    return "█" * n + "░" * (ancho - n)


def mmss(s):
    s = max(0, int(s))
    return f"{s // 60:02d}:{s % 60:02d}"


def fase(m, ahora):
    """(nombre, numero, transcurrido, total) de la fase actual."""
    t0 = m.get("carga_inicio")
    if t0 is None:
        return "PRECARGA", 0, None, None
    t = ahora - t0
    if "falla_inicio" not in m:
        return "NORMAL", 1, t, T_NORMAL
    tf = ahora - m["falla_inicio"]
    if "falla_fin" not in m:
        return "FALLA (Open Finance caido)", 2, tf, T_FALLA
    if "carga_fin" not in m:
        return "RECUPERACION", 3, ahora - m["falla_fin"], T_RECUP or None
    if "evidencias" not in m:
        return "DUPLICADOS + EVIDENCIAS", 4, ahora - m["carga_fin"], 70
    return "ANALISIS", 4, None, None


def proxima(m, ahora):
    t0 = m.get("carga_inicio")
    if t0 is None:
        return None
    plan = [(t0 + T_NORMAL, "APAGAR OPEN FINANCE", "falla_inicio")]
    if T_BROKER >= 0:
        plan.append((t0 + T_NORMAL + T_BROKER, "REINICIO DEL BROKER kafka2", "broker_reinicio"))
    if T_REPLICA >= 0:
        plan.append((t0 + T_NORMAL + T_REPLICA, "MATAR UNA REPLICA DE COTIZACION", "replica_detenida"))
    plan.append((t0 + T_NORMAL + T_FALLA, "RESTAURAR OPEN FINANCE", "falla_fin"))
    for cuando, que, marca in sorted(plan):
        if marca not in m:
            return que, cuando - ahora
    return None


def precarga_estado():
    try:
        v = get_json(f"{COTIZACION_URL}/admin/vista/estado", timeout=3)
        return f"perfiles en la vista: {v.get('perfilesEnVista')} | lag Kafka: {v.get('lagTotal')}"
    except Exception:
        return "esperando a Cotizacion..."


def main():
    k6 = K6()
    inicio = time.time()
    while True:
        ahora = time.time()
        m = marcas()
        k6.leer()
        mon = ultimo_monitor()
        nombre, num, trans, total = fase(m, ahora)
        o = []
        o.append(f"{B}{CIAN}EXP-014 · QS-047 · corrida {CORRIDA} (modo {MODO}){R}   "
                 f"hora real {B}{datetime.now():%H:%M:%S}{R}   total {mmss(ahora - inicio)}")
        o.append("─" * 78)
        if total:
            o.append(f"{B}FASE {num}/4: {nombre:<28}{R} {barra(trans / total)} {int(100 * min(1, trans / total)):3d}%  "
                     f"{mmss(trans)} / {mmss(total)}")
        else:
            o.append(f"{B}FASE {num}/4: {nombre}{R}  {'.' * (int(ahora) % 4 + 1)}")
        o.append("")
        if num == 0:
            o.append("  " + precarga_estado())
        else:
            of_caido = "open_finance_apagado" in m and "open_finance_restaurado" not in m
            if of_caido and "open_finance_caido" not in m:
                of = f"{AMARILLO}{B}APAGANDOSE...{R}"
            else:
                of = f"{ROJO}{B}CAIDO{R}" if of_caido else f"{VERDE}ARRIBA{R}"
            tot = k6.ok + k6.mal
            disp = f"{100 * k6.ok / tot:.2f} %" if tot else "-"
            color = VERDE if k6.mal == 0 else AMARILLO
            p95 = k6.p95()
            o.append(f"  Open Finance: {of}   Circuito: {B}{mon.get('circuito', '-')}{R}   "
                     f"Tareas ECS cotizacion={mon.get('cotizacionTareas', '-')} open-finance={mon.get('openFinanceTareas', '-')}")
            o.append(f"  Cotizaciones OK: {color}{B}{k6.ok:,}{R} de {tot:,} ({color}{disp}{R})   "
                     f"p95 ult. 30 s: {B}{f'{p95:.0f} ms' if p95 else '-'}{R}")
            o.append(f"  Kafka lag: {B}{mon.get('lagTotal', '-')}{R}   Perfiles en vista: {mon.get('perfilesEnVista', '-')}   "
                     f"Eventos aplicados: {mon.get('aplicados', '-')}   Duplicados descartados: {mon.get('duplicados', '-')}")
        o.append("")
        prox = proxima(m, ahora)
        if prox:
            que, falta = prox
            if falta <= 30:
                o.append(f"  {ROJO}{B}⚠️  EN {int(max(0, falta))} s: {que}  ⚠️{R}")
            else:
                o.append(f"  Proxima intervencion: {B}{que}{R} en {AMARILLO}{mmss(falta)}{R}")
        else:
            o.append("  Sin mas intervenciones programadas.")
        o.append("─" * 78)
        o.append(f"{B}Bitacora{R}")
        for ev, ts in sorted(m.items(), key=lambda x: x[1])[-10:]:
            o.append(f"  {datetime.fromtimestamp(ts):%H:%M:%S}  {NOMBRES.get(ev, ev)}")
        sys.stdout.write("\033[H\033[2J" + "\n".join(o) + "\n")
        sys.stdout.flush()
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
