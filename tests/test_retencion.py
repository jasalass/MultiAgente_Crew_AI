"""Supresión y retención de archivos y memoria, sin embeddings remotos."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import threading
from zipfile import ZipFile

import numpy as np
import pytest

from backend.api.store import RunStore
from backend.delphi.conocimiento import BaseConocimiento, IndiceVectorial
from backend.delphi.models import ConfigRun, EstadoRun, Proyecto
from backend.delphi.privacidad import PoliticaPrivacidad, usar_politica


AHORA = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


def config():
    return ConfigRun(proyecto=Proyecto(nombre="Portal", objetivo="Administrar reservas",
                                      texto_original="# Portal"),
                     expertos=["arquitectura", "cloud", "desarrollo", "seguridad", "devops"])


def run(store, estado="finalizado", antiguedad=4):
    creado = store.crear(config())
    fecha = AHORA - timedelta(days=antiguedad)
    return store.actualizar(creado.run_id, estado=estado, creado=fecha,
                            finalizado=fecha if estado not in {"en_cola", "ejecutando"} else None)


def documento(run_id, texto="reservas clinicas"):
    return {"run_id": run_id, "texto": texto, "proyecto": "Portal", "decisiones": [], "riesgos": []}


def guardar_memoria(base, ids):
    indice = IndiceVectorial([documento(i) for i in ids], np.eye(len(ids), dtype=np.float32))
    indice.guardar(base._base_memoria)


def test_eliminar_borra_run_eventos_metricas_adr_y_memoria(tmp_path):
    store = RunStore(tmp_path / "runs")
    terminado = run(store)
    carpeta = store._dir(terminado.run_id)
    (carpeta / "adr").mkdir()
    (carpeta / "adr" / "ADR-001.md").write_text("test", encoding="utf-8")
    (carpeta / "metricas.jsonl").write_text('{"tipo":"meta"}\n', encoding="utf-8")
    base = BaseConocimiento(None, dir_memoria=tmp_path / "memoria")
    guardar_memoria(base, [terminado.run_id, "run-conservado"])
    store.eliminar(terminado.run_id, base.olvidar)
    assert not carpeta.exists() and store.listar() == []
    with pytest.raises(KeyError):
        store.obtener(terminado.run_id)
    recargada = BaseConocimiento(None, dir_memoria=tmp_path / "memoria")
    assert [d["run_id"] for d in recargada.memoria.documentos] == ["run-conservado"]
    np.testing.assert_array_equal(recargada.memoria.vectores, [[0, 1]])
    assert RunStore(tmp_path / "runs").listar() == []


@pytest.mark.parametrize("estado", ["en_cola", "ejecutando"])
def test_no_se_eliminan_activos_ni_se_invoca_olvidar(tmp_path, estado):
    store = RunStore(tmp_path)
    activo = run(store, estado)
    llamados = []
    with pytest.raises(ValueError, match="activo"):
        store.eliminar(activo.run_id, llamados.append)
    assert not llamados and store._dir(activo.run_id).exists()


def test_purga_solo_terminales_vencidos_y_no_reescribe_retenidos(tmp_path):
    store = RunStore(tmp_path)
    vencidos = [run(store, estado, antiguedad=3) for estado in ("finalizado", "error", "cancelado")]
    retenidos = [run(store, estado, antiguedad=20) for estado in ("en_cola", "ejecutando")]
    retenidos += [run(store, "cancelado", antiguedad=1), run(store, "finalizado", antiguedad=1)]
    anteriores = {e.run_id: (store._dir(e.run_id) / "estado.json").read_bytes() for e in retenidos}
    llamados = []
    assert set(store.purgar_expirados(2, AHORA, llamados.append)) == {e.run_id for e in vencidos}
    assert set(llamados) == {e.run_id for e in vencidos}
    for e in retenidos:
        assert (store._dir(e.run_id) / "estado.json").read_bytes() == anteriores[e.run_id]


@pytest.mark.parametrize("dias", [0, -1, True, float("inf"), float("nan"), "2"])
def test_retencion_rechaza_plazos_ambiguos(tmp_path, dias):
    with pytest.raises(ValueError, match="positivo"):
        RunStore(tmp_path).purgar_expirados(dias, AHORA)


def test_fallo_de_olvidar_conserva_run_y_permite_reintentar(tmp_path):
    store = RunStore(tmp_path)
    terminado = run(store)

    def falla(_):
        raise OSError("fallo de persistencia")

    with pytest.raises(OSError):
        store.eliminar(terminado.run_id, falla)
    assert store.obtener(terminado.run_id).estado == "finalizado"
    assert store._dir(terminado.run_id).exists()
    store.eliminar(terminado.run_id, lambda _: False)
    assert store.listar() == []


def test_fallo_de_disco_no_anuncia_exito_y_callback_puede_repetirse(tmp_path, monkeypatch):
    import backend.api.store as modulo
    store = RunStore(tmp_path)
    terminado = run(store)
    borrar = modulo.shutil.rmtree
    llamados = []
    monkeypatch.setattr(modulo.shutil, "rmtree", lambda _: (_ for _ in ()).throw(OSError("ocupado")))
    with pytest.raises(OSError):
        store.eliminar(terminado.run_id, llamados.append)
    assert store.obtener(terminado.run_id).estado == "finalizado"
    monkeypatch.setattr(modulo.shutil, "rmtree", borrar)
    store.eliminar(terminado.run_id, llamados.append)
    assert llamados == [terminado.run_id, terminado.run_id]


def test_run_inexistente_o_ruta_ajena_no_borra_ni_memoria(tmp_path):
    store = RunStore(tmp_path / "runs")
    exterior = tmp_path / "exterior"
    exterior.mkdir()
    (exterior / "protegido.txt").write_text("preservar", encoding="utf-8")
    llamados = []
    with pytest.raises(KeyError):
        store.eliminar("../exterior", llamados.append)
    # Un estado manipulado en memoria tampoco habilita traversal.
    terminado = run(store)
    store._estados["../exterior"] = terminado
    with pytest.raises(ValueError, match="inválido"):
        store.eliminar("../exterior", llamados.append)
    assert (exterior / "protegido.txt").exists() and not llamados


def test_enlace_de_run_no_se_sigue(tmp_path):
    store = RunStore(tmp_path / "runs")
    terminado = run(store)
    exterior = tmp_path / "exterior"
    exterior.mkdir()
    ruta = store._dir(terminado.run_id)
    (ruta / "estado.json").unlink()
    ruta.rmdir()
    try:
        ruta.symlink_to(exterior, target_is_directory=True)
    except OSError:
        pytest.skip("Crear symlinks requiere permisos adicionales en este Windows")
    with pytest.raises(ValueError, match="enlace"):
        store.eliminar(terminado.run_id)
    assert exterior.exists()


def test_olvidar_no_embebe_y_borra_la_ultima_fila_sin_indice_obsoleto(tmp_path):
    def prohibido(_):
        pytest.fail("La supresión nunca debe llamar embeddings")
    base = BaseConocimiento(prohibido, dir_memoria=tmp_path)
    guardar_memoria(base, ["run-1", "run-2", "run-3"])
    assert base.olvidar("run-2") is True
    np.testing.assert_array_equal(base.memoria.vectores, [[1, 0, 0], [0, 0, 1]])
    assert base.olvidar("run-2") is False
    base.olvidar("run-1")
    base.olvidar("run-3")
    recargada = BaseConocimiento(prohibido, dir_memoria=tmp_path)
    assert recargada.memoria.documentos == []
    assert recargada.memoria.vectores.shape[0] == 0


def test_memoria_legacy_se_sanea_antes_de_recuperar_y_reescribir(tmp_path):
    base = BaseConocimiento(None, dir_memoria=tmp_path)
    IndiceVectorial([documento("run-borrar"), documento("run-conservar", "Correo contacto@example.com y secreto-opaco")],
                    np.eye(2)).guardar(base._base_memoria)
    politica = PoliticaPrivacidad(secretos_conocidos=("secreto-opaco",))
    with usar_politica(politica):
        assert "contacto@example.com" not in json.dumps(base.memoria.documentos)
        base.olvidar("run-borrar")
    serializado = base._base_memoria.with_suffix(".json").read_text(encoding="utf-8")
    assert "contacto@example.com" not in serializado and "secreto-opaco" not in serializado
    assert not base._base_memoria.with_suffix(".npz").exists()   # embeddings legacy invalidados
    assert BaseConocimiento(None, dir_memoria=tmp_path).memoria.vectores is None


def test_reinicio_y_descargas_no_republican_pii_o_secretos_legacy(tmp_path):
    store = RunStore(tmp_path)
    estado = store.crear(config())
    carpeta = store._dir(estado.run_id)
    original = estado.model_dump(mode="json")
    original["config"]["proyecto"]["objetivo"] = "Contacto viejo@example.com secreto-local"
    (carpeta / "estado.json").write_text(json.dumps(original), encoding="utf-8")
    (carpeta / "informe.md").write_text("viejo@example.com secreto-local", encoding="utf-8")
    (carpeta / "adr").mkdir()
    (carpeta / "adr" / "ADR-001.md").write_text("viejo@example.com secreto-local", encoding="utf-8")
    with usar_politica(PoliticaPrivacidad(secretos_conocidos=("secreto-local",))):
        recargado = RunStore(tmp_path)                 # reescribe el estado activo como error
        publicado = (carpeta / "estado.json").read_text(encoding="utf-8")
        assert EstadoRun.model_validate_json(publicado).estado == "error"
        assert "viejo@example.com" not in publicado and "secreto-local" not in publicado
        assert "viejo@example.com" not in recargado.informe_md(estado.run_id)
        with ZipFile(BytesIO(recargado.adr_zip(estado.run_id))) as zip_adr:
            assert "secreto-local" not in zip_adr.read("ADR-001.md").decode("utf-8")


def test_descarga_zip_completa_antes_de_la_supresion(tmp_path, monkeypatch):
    store = RunStore(tmp_path)
    terminado = run(store)
    adr = store._dir(terminado.run_id) / "adr"
    adr.mkdir()
    (adr / "ADR-001.md").write_text("contenido", encoding="utf-8")
    entrando, liberar, eliminado = threading.Event(), threading.Event(), threading.Event()
    escribir = ZipFile.writestr

    def lento(self, *args, **kwargs):
        entrando.set()
        assert liberar.wait(3)
        return escribir(self, *args, **kwargs)
    monkeypatch.setattr(ZipFile, "writestr", lento)
    descarga = threading.Thread(target=store.adr_zip, args=(terminado.run_id,))
    descarga.start()
    assert entrando.wait(3)

    def eliminar():
        store.eliminar(terminado.run_id)
        eliminado.set()
    borrado = threading.Thread(target=eliminar)
    borrado.start()
    assert not eliminado.wait(.05)                    # el ZIP retiene el lock de lectura
    liberar.set()
    descarga.join(3)
    borrado.join(3)
    assert eliminado.is_set() and not store._dir(terminado.run_id).exists()


def test_memoria_simulada_y_real_permanecen_separadas(tmp_path):
    real = BaseConocimiento(None, dir_memoria=tmp_path / "memoria")
    simulada = BaseConocimiento(None, dir_memoria=tmp_path / "memoria_simulada")
    guardar_memoria(real, ["run-real"])
    guardar_memoria(simulada, ["run-simulado"])
    assert simulada.olvidar("run-real") is False
    assert real.memoria.documentos[0]["run_id"] == "run-real"
    assert simulada.buscar_analisis("reservas")[0][1]["run_id"] == "run-simulado"


def test_otra_instancia_recarga_y_no_resucita_un_analisis_suprimido(tmp_path):
    primera = BaseConocimiento(None, dir_memoria=tmp_path)
    segunda = BaseConocimiento(None, dir_memoria=tmp_path)
    guardar_memoria(primera, ["run-1", "run-2"])
    assert len(segunda.memoria.documentos) == 2
    primera.olvidar("run-1")
    assert [d["run_id"] for d in segunda.memoria.documentos] == ["run-2"]
    segunda.recordar({"proyecto": {"nombre": "Portal", "objetivo": "reservas"}}, "run-3")
    assert [d["run_id"] for d in primera.memoria.documentos] == ["run-2", "run-3"]


def test_escritura_parcial_de_npz_no_asocia_vectores_a_otros_documentos(tmp_path, monkeypatch):
    base = BaseConocimiento(None, dir_memoria=tmp_path)
    guardar_memoria(base, ["run-1", "run-2"])
    reemplazar = Path.replace

    def falla_json(self, destino):
        if str(destino).endswith("analisis.json"):
            raise OSError("fallo antes de publicar JSON")
        return reemplazar(self, destino)
    monkeypatch.setattr(Path, "replace", falla_json)
    with pytest.raises(OSError):
        base.olvidar("run-1")
    # El JSON anterior sigue siendo autoridad y los vectores parciales se descartan.
    assert [d["run_id"] for d in base.memoria.documentos] == ["run-1", "run-2"]
    assert base.memoria.vectores is None
    assert not list(tmp_path.glob("*.tmp"))
    monkeypatch.setattr(Path, "replace", reemplazar)
    assert base.olvidar("run-1")
    assert [d["run_id"] for d in BaseConocimiento(None, dir_memoria=tmp_path).memoria.documentos] == ["run-2"]


def test_busqueda_y_olvido_se_pueden_superponer_sin_resucitar_memoria(tmp_path):
    entrando, liberar = threading.Event(), threading.Event()

    def esperar_embedding(_):
        entrando.set()
        assert liberar.wait(3)
        return np.array([[1, 0]], dtype=np.float32)
    base = BaseConocimiento(esperar_embedding, dir_memoria=tmp_path)
    guardar_memoria(base, ["run-1", "run-2"])
    hilo = threading.Thread(target=base.buscar_analisis, args=("reservas",))
    hilo.start()
    assert entrando.wait(3)
    assert base.olvidar("run-1")
    liberar.set()
    hilo.join(3)
    assert not hilo.is_alive()
    assert [d["run_id"] for d in base.memoria.documentos] == ["run-2"]
