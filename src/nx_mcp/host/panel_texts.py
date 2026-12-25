"""What the agent panel says, in Russian and English (NX-free).

``view`` turns the host's state into the few texts ``host/panel.py`` draws. English step
lines are the tools' own summaries; Russian ones use ``TOOLS``, a short name per tool. The
request card always adds the exact English summary, so nothing is approved by a
translation alone. A text without a translation shows in English.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

LANGUAGES = ("ru", "en")

UI: dict[str, dict[str, str]] = {
    "ru": {
        "title": "Агент NX", "mode": "Режим", "auto": "Автоматически", "ask": "Спрашивать меня",
        "activity": "Действия", "parts": "Детали в работе", "log": "Журнал",
        "show": "Показать деталь", "history": "История детали", "once": "Выполнить",
        "all": "Выполнять все", "decline": "Отклонить", "ready": "Готов",
        "running": "Выполняется: {what}", "answer": "Ждёт вашего ответа",
        "dialog": "Открыт диалог NX: {what}", "engineer": "Ждёт, пока вы закончите команду",
        "wants": "Агент хочет: {what}", "left": "Ответьте за {left} с.",
        "more": "Ещё в очереди: {more}.", "no_parts": "Агент не открывал деталей",
        "no_steps": "Действий пока нет", "allow": "Разрешить агенту менять {name}",
        "reads": "Просмотр модели", "times": "{what}, {n} раз", "you": "Вы изменили модель",
        "skipped": "Пропущено: {what}", "plan": "{step} из {total}",
        "modified": "изменена", "saved": "сохранена", "new": "новая",
        "rolled_back": "ошибка, отменено", "not_started": "не выполнено",
        "not_applicable": "ошибка, модель не менялась", "partial": "выполнено частично, проверьте",
        "unknown": "результат неизвестен, проверьте", "script": "Команда агента",
        "minimize": "Свернуть", "close": "Закрыть и остановить агента",
    },
    "en": {
        "title": "NX Agent", "mode": "Mode", "auto": "Automatic", "ask": "Ask me first",
        "activity": "Activity", "parts": "Parts in use", "log": "Open Log",
        "show": "Show Part", "history": "Part History", "once": "Run",
        "all": "Run All", "decline": "Decline", "ready": "Ready",
        "running": "Running: {what}", "answer": "Waiting for your answer",
        "dialog": "NX dialog is open: {what}", "engineer": "Waiting until you finish your command",
        "wants": "Agent wants to: {what}", "left": "Answer within {left} s.",
        "more": "{more} more waiting.", "no_parts": "No agent part is loaded",
        "no_steps": "No activity yet", "allow": "Allow agent to change {name}",
        "reads": "Read the model", "times": "{what}, {n} times", "you": "You changed the model",
        "skipped": "Skipped: {what}", "plan": "{step} of {total}",
        "modified": "modified", "saved": "saved", "new": "new",
        "rolled_back": "failed, rolled back", "not_started": "not run",
        "not_applicable": "failed, model unchanged", "partial": "partly applied, check the model",
        "unknown": "outcome unknown, check the model", "script": "Agent command",
        "minimize": "Minimize", "close": "Close and stop the agent",
    },
}  # fmt: skip

# Tool name without nx_ = its Russian name on the panel.
_TOOLS = """
activate_application=Переход в приложение|activate_drawing_sheet=Активация листа|activate_part=Активация детали
analyze_body_changes=Сравнение тел|analyze_curve=Анализ кривой|analyze_faces=Анализ граней|analyze_topology_study=Анализ оптимизации
cancel_operation=Отмена операции|capture_studio_views=Студийные снимки|capture_view=Снимок вида
check_continuity=Проверка непрерывности|check_drawing=Проверка чертежа|check_drawing_changes=Сравнение версий чертежа|check_face_continuity=Проверка стыка граней
check_interference=Проверка пересечений|check_model=Проверка модели|check_sketch=Проверка эскиза|close_part=Закрытие детали|convert_files=Преобразование файлов
create_anchor=Точка привязки|create_arrangement=Расстановка сборки|create_assembly=Сборка|create_assembly_constraint=Сопряжение|create_assembly_cut=Вырез в сборке
create_balloons=Позиции на чертеже|create_basic_part=Типовая деталь|create_bearings=Подшипники|create_blend=Скругление|create_blend_corner=Скругление угла
create_boolean=Булева операция|create_bounded_plane=Ограниченная плоскость|create_bridge_curve=Кривая сопряжения|create_bridge_surface=Поверхность перехода|create_cable=Кабель
create_centerline=Осевая линия|create_chamfer=Фаска|create_checkpoint=Точка возврата|create_clearance_set=Набор зазоров|create_combined_projection=Комбинированная проекция
create_component=Добавление компонента|create_component_group=Группа компонентов|create_component_mirror=Зеркальные компоненты|create_component_pattern=Массив компонентов
create_curve_on_surface=Кривая на поверхности|create_datum_axis=Координатная ось|create_datum_csys=Система координат|create_datum_plane=Координатная плоскость|create_datum_point=Точка
create_decal=Наклейка|create_deformable_definition=Деформируемая деталь|create_delete_body=Удаление тела|create_directory=Создание папки|create_draft=Уклон граней|create_draft_body=Уклон тела
create_drawing_dimension=Размер на чертеже|create_drawing_sheet=Лист чертежа|create_drawing_symbol=Обозначение на чертеже|create_drawing_table=Таблица на чертеже|create_drawing_view=Вид чертежа
create_emboss=Рельеф|create_emboss_body=Рельеф по телу|create_explosion=Разнесённый вид|create_explosion_trace=Линия разнесения|create_extract=Извлечение геометрии|create_extrude=Вытягивание
create_face_blend=Скругление граней|create_face_copy=Копирование граней|create_face_label=Метка граней|create_face_paste=Вставка граней|create_fasteners=Крепёж
create_features_from_body=Восстановление дерева|create_fill_hole=Заполнение отверстия|create_fit_curve=Аппроксимация кривой|create_gdt=Допуск формы|create_general_conic=Коническая кривая
create_grooves=Канавки и пазы|create_hatch=Штриховка|create_helix=Спираль|create_hole=Отверстие|create_interpart_link=Связь между деталями|create_intersection_curve=Кривая пересечения
create_isocline_curves=Изоклины|create_isoparametric_curves=Изопараметрические кривые|create_joined_curve=Объединение кривых|create_joint=Шарнир|create_law_curve=Кривая по закону
create_law_extension=Расширение по закону|create_loft=Поверхность по сечениям|create_measurement=Измерение в дереве|create_mesh_surface=Поверхность по сетке|create_midsurface=Средняя поверхность
create_mirror=Зеркальное отражение|create_mirror_curve=Зеркальная кривая|create_n_sided_surface=N-сторонняя поверхность|create_note=Текст на чертеже|create_offset_curve=Смещение кривой
create_offset_emboss=Рельеф смещением|create_offset_surface=Смещение поверхности|create_part=Новая деталь|create_part_drawing=Чертёж детали|create_part_family=Семейство деталей
create_part_family_table=Таблица семейства|create_part_variants=Варианты детали|create_patch_body=Заплатка тела|create_pattern=Массив|create_primitive=Примитив|create_projected_curve=Проекция кривой
create_reference_set=Ссылочный набор|create_refit_face=Перестроение грани|create_revolve=Вращение|create_rib=Ребро|create_ruled=Линейчатая поверхность|create_scale=Масштаб
create_section_curves=Кривые сечения|create_section_view=Сечение|create_sew=Сшивка|create_sheet_extension=Удлинение поверхности|create_sheet_metal_callout=Выноска листовой детали
create_sheet_metal_feature=Листовой металл|create_sheet_sketch=Эскиз на листе|create_sheet_symbol=Символ на листе|create_shell=Оболочка|create_simplified_assembly=Упрощение сборки
create_sketch=Эскиз|create_sketch_constraints=Ограничения эскиза|create_sketch_copy=Копия кривых эскиза|create_sketch_corner=Угол эскиза|create_sketch_curves=Кривые эскиза
create_sketch_dimensions=Размеры эскиза|create_sketch_projection=Проекция в эскиз|create_snapshot=Снимок файла|create_spline=Сплайн|create_surface_analysis=Анализ поверхности
create_sweep=Заметание|create_sweep_along_guide=Заметание вдоль направляющей|create_swept_volume=Заметаемый объём|create_t_slots=Т-образные пазы|create_text=Текст|create_thicken=Утолщение
create_thread=Резьба|create_topology_condition=Условие оптимизации|create_topology_environment=Окружение оптимизации|create_topology_study=Задача оптимизации|create_transform=Перенос тел
create_trim_body=Обрезка тела|create_trim_curve=Обрезка кривой|create_trim_sheet=Обрезка поверхности|create_tube=Труба|create_undercuts=Проточки|create_unsew=Разделение на поверхности
create_untrim=Снятие обрезки|create_variable_offset=Переменное смещение|create_variational_sweep=Вариационное заметание|create_view_dimensions=Размеры вида|create_wave_link=Связь WAVE
create_wrap_geometry=Обёртка геометрии|delete_clearance_set=Удаление набора зазоров|delete_decal=Удаление наклеек|delete_file=Удаление файла|delete_kf_rule=Удаление правила KF
delete_objects=Удаление объектов|delete_results=Удаление результатов|delete_surface_analysis=Удаление анализа|delete_topology_results=Удаление результатов оптимизации|download_file=Чтение файла
edit_annotation=Правка аннотации|edit_arrangement=Правка расстановки|edit_assembly_constraint=Правка сопряжения|edit_blend_order=Порядок скруглений|edit_component=Правка компонентов
edit_component_group=Правка группы|edit_component_pattern=Правка массива компонентов|edit_dimension=Правка размера|edit_drawing_table=Правка таблицы|edit_drawing_view=Правка вида
edit_edges=Перемещение рёбер|edit_explosion=Правка разнесения|edit_explosion_trace=Правка линии разнесения|edit_face_region=Смещение области|edit_face_relation=Взаимосвязь граней
edit_faces=Правка граней|edit_feature=Правка элемента|edit_section_view=Правка сечения|edit_sketch_curves=Правка кривых эскиза|export_assembly=Экспорт сборки|export_bend_list=Экспорт таблицы гибов
export_bill_of_materials=Экспорт спецификации|export_drawing=Экспорт чертежа|export_explosion_animation=Экспорт анимации|export_expressions=Экспорт выражений|export_flat_pattern=Экспорт развёртки
export_freecad=Экспорт в FreeCAD|export_inspection_report=Экспорт отчёта проверки|export_mass_report=Экспорт отчёта о массе|export_model=Экспорт модели|export_profile=Экспорт профиля
find_geometry=Поиск геометрии|find_holes=Поиск отверстий|finish_license_borrowing=Возврат лицензий|finish_preview=Завершение просмотра|finish_sketch=Завершение эскиза
get_appearance=Чтение внешнего вида|get_attributes=Чтение атрибутов|get_bend_list=Таблица гибов|get_bill_of_materials=Спецификация|get_camera=Чтение камеры|get_change_log=Чтение истории детали
get_dimension=Чтение размера|get_drawing_plan=План чертежа|get_drawing_table=Чтение таблицы|get_drawing_view=Чтение вида|get_explosion=Чтение разнесения|get_feature=Чтение элемента
get_kf_rules=Чтение правил KF|get_license_borrowing=Взятые лицензии|get_material=Чтение материалов|get_model_summary=Сводка модели|get_operation=Состояние операции
get_part_family=Чтение семейства|get_result=Чтение результата|get_sheet_metal=Чтение листовой детали|get_sheet_metal_defaults=Параметры листового металла|get_sketch=Чтение эскиза
get_standard_part=Стандартная деталь|get_status=Состояние NX|get_topology_study=Чтение оптимизации|get_true_shading=Чтение затенения|get_visual_material=Чтение визуального материала
import_expressions=Импорт выражений|import_freecad=Импорт из FreeCAD|import_model=Импорт модели|import_points=Импорт точек|list_arrangements=Список расстановок|list_assembly_constraints=Список сопряжений
list_checkpoints=Список точек возврата|list_clearance_sets=Список наборов зазоров|list_component_groups=Список групп|list_components=Список компонентов|list_files=Список файлов
list_lights=Список источников света|list_materials=Список материалов|list_objects=Список объектов|list_parts=Список деталей|list_snapshots=Список снимков|list_thread_sizes=Размеры резьбы
list_view_edges=Рёбра вида|list_visual_materials=Список визуальных материалов|measure_angle=Измерение угла|measure_assembly_mass=Масса сборки|measure_bounds=Габариты
measure_distance=Измерение расстояния|measure_mass=Масса|measure_mesh=Измерение сетки|measure_section=Измерение сечения|measure_section_inertia=Момент инерции сечения
measure_wall_thickness=Толщина стенок|open_part=Открытие детали|preview_changes=Предпросмотр изменений|redo_operation=Повтор операции|resolve_reference=Поиск по ссылке
restore_checkpoint=Возврат к точке|restore_display=Возврат отображения|restore_snapshot=Восстановление снимка|run_batch=Пакет операций|run_clearance_set=Расчёт зазоров
run_fem_analysis=Расчёт прочности|run_journal=Скрипт агента|run_motion_sweep=Движение механизма|run_topology_study=Расчёт оптимизации|save_all=Сохранение всех деталей|save_part=Сохранение детали
save_presentation=Сохранение вида|save_snippet=Сохранение скрипта|set_appearance=Внешний вид|set_arrangement_component=Компонент в расстановке|set_attributes=Атрибуты|set_camera=Камера
set_component_deformation=Деформация компонента|set_component_mass=Масса компонента|set_component_pose=Положение компонента|set_current_feature=Текущий элемент|set_explosion_display=Показ разнесения
set_expression=Выражение|set_feature_order=Порядок элементов|set_feature_suppression=Подавление элемента|set_highlight=Подсветка|set_kf_rule=Правило KF|set_license_borrowing=Взятие лицензий
set_light=Источник света|set_lighting_preset=Освещение|set_looks=Оформление|set_material=Материал|set_name=Имя|set_sheet_borders=Рамка листа|set_sheet_image=Рисунок на листе
set_sheet_metal_defaults=Настройка листового металла|set_topology_contour=Показ результата оптимизации|set_true_shading=Затенение|set_view_sectioning=Сечение вида|set_view_settings=Настройка вида
set_visibility=Видимость|set_visual_material=Визуальный материал|undo_operation=Отмена шага|update_annotations=Обновление аннотаций|update_assembly=Обновление сборки
update_kf_rules=Обновление правил KF|update_model=Обновление модели|upload_file=Запись файла
"""
TOOLS = {
    "nx_" + name.strip(): text.strip()
    for name, _, text in (row.partition("=") for row in re.split(r"[|\n]", _TOOLS) if row)
}

# The host's notices (interactive.py, host/buttons.py): English pattern -> Russian text.
_NOTICES = [
    (r"You allowed the agent to change (.+)\.", r"Вы разрешили агенту менять \1."),
    (r"The agent may no longer change (.+)\.", r"Агент больше не может менять \1."),
    (r"That part is no longer loaded\.", "Эта деталь уже закрыта."),
    (r"Finish your NX command first.*", "Сначала завершите команду NX."),
    (r"Showing (.+) in its NX tab\.", r"Показана деталь \1."),
    (r"NX did not show (.+?): .*", r"NX не показал деталь \1."),
    (r"Cannot find the change log: .*", "Не удалось найти историю детали."),
    (r"No part is loaded\.", "Нет открытых деталей."),
    (r"The agent has changed no part yet.*", "Агент ещё не менял детали."),
    (r"The agent has not changed (.+) yet; .*", r"Агент ещё не менял \1. Открыта папка истории."),
    (r"Cannot open (.+?): .*", r"Не удалось открыть \1."),
    (r"No agent activity logged yet\.", "Журнал пока пуст."),
    (r"An agent step was not run: an NX dialog.*", "Шаг не выполнен: открыт диалог NX."),
    (r"An agent step was not run: you were busy.*", "Шаг не выполнен: вы работали в NX."),
    (r"The agent's request expired after (\d+) s.*", r"Запрос не выполнен: нет ответа за \1 с."),
    (r"You declined.*", "Вы отклонили запрос агента."),
    (r"NX MCP bridge is already running.*", "Агент уже запущен."),
    (r"Answered NX dialog “(.+?)” with OK.*", r"Диалог NX «\1» закрыт кнопкой ОК."),
]  # fmt: skip


def notice(text: str, lang: str) -> str:
    text = " ".join(str(text).split())
    if lang == "ru":
        for pattern, russian in _NOTICES:
            match = re.fullmatch(pattern, text)
            if match:
                return match.expand(russian)
    return text


def step(method: str, summary: str | None, lang: str) -> str:
    """A step's name: the tool's own summary in English, its short name in Russian."""
    if lang == "ru":
        return TOOLS.get(method) or UI["ru"]["script"]
    return summary or method


def _entry(entry: Any, lang: str) -> tuple[str, str, bool]:
    """``(clock, text, failed)`` of one ``activity.Entry``."""
    from nx_mcp.activity import ENGINEER_CHANGE

    say = UI[lang]
    clock = time.strftime("%H:%M", time.localtime(entry.started))
    if entry.note == ENGINEER_CHANGE:
        n = entry.repeats
        return clock, say["times"].format(what=say["you"], n=n) if n > 1 else say["you"], False
    if entry.label == "SKIPPED":
        return clock, say["skipped"].format(what=step(entry.method, entry.summary, lang)), True
    if entry.note:
        return clock, notice(entry.note, lang), False
    part = f"{entry.part}: " if entry.part else ""
    if entry.inspections:
        n = entry.inspections
        text = say["times"].format(what=say["reads"], n=n) if n > 1 else say["reads"]
        return clock, part + text, False
    text = part + step(entry.method, entry.summary, lang)
    if entry.ok:
        return clock, text + (f": {entry.created}" if entry.created else ""), False
    return clock, f"{text}: {say.get(entry.outcome or '', say['unknown'])}", True


def _status(host: Any, lang: str) -> tuple[str, str]:
    """``(colour name, text)`` of the status line."""
    say = UI[lang]
    if host.running_method:
        if host.blocked_by is not None:
            title = str(host.blocked_by.get("title") or "")
            return "dialog", say["dialog"].format(what=title).rstrip(": ")
        text = say["running"].format(what=step(host.running_method, host.current_summary, lang))
        plan = host.plan
        if plan and host.plan_text():
            text += "  " + say["plan"].format(step=plan[0], total=plan[1])
        return "running", text
    if host.waiting_count:
        return "waiting", say["answer"]
    if host.busy_wait is not None:
        return "waiting", say["engineer"]
    return "ready", say["ready"]


def view(host: Any, lang: str) -> dict[str, Any]:
    """Everything the panel shows of ``host`` (``InteractiveHost``) now."""
    say = UI[lang]
    colour, status = _status(host, lang)
    card: list[str] = []
    if host.waiting_count and not host.requested_mode and not host.running_method:
        call = host.card[0] if host.card else None
        method = getattr(call, "method", "")
        card = [say["wants"].format(what=step(method, host.waiting_summary, lang))]
        if lang == "ru" and host.waiting_summary:
            card.append(str(host.waiting_summary))
        if host.waiting_intent:
            card.append(f"«{host.waiting_intent}»")
        last = say["left"].format(left=max(0, int(host._hold_left())))
        if host.waiting_count > 1:
            last += " " + say["more"].format(more=host.waiting_count - 1)
        card.append(last)
    notes = [host.untested_line(), host.update_line(), host._notice_line()]
    return {
        "status": (colour, status),
        "mode": host.requested_mode or host.mode,
        "card": card,
        "note": next((notice(n, lang) for n in reversed(notes) if n), ""),
        "steps": [_entry(e, lang) for e in reversed(list(host.activity.entries))],
        "parts": [
            (row["key"], Path(str(row["file"])).name, say.get(row["state"], row["state"]))
            for row in getattr(host, "_parts_rows", ())
        ],
    }
