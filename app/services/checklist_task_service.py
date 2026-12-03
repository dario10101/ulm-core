"""Logica de negocio de tareas concretas de una semana de checklist (no las de
template). Las rutas dependen de esto, nunca del repository directamente."""

from datetime import UTC, datetime

from app.db.models.checklist import ChecklistTask
from app.repositories.category_repository import CategoryRepository
from app.repositories.task_repository import TaskRepository
from app.repositories.week_repository import WeekRepository
from app.schemas.checklist import CategoryStatus, Importance, TaskRead, TaskStatus
from app.services.errors import (
    CategoryNotFoundError,
    TaskNotFoundError,
    TaskOnLastDayError,
    WeekClosedError,
    WeekNotFoundError,
)
from app.services.mappers import checklist_task_to_read


class ChecklistTaskService:
    def __init__(
        self,
        task_repository: TaskRepository,
        week_repository: WeekRepository,
        category_repository: CategoryRepository,
    ) -> None:
        self._task_repository = task_repository
        self._week_repository = week_repository
        self._category_repository = category_repository

    def list_tasks_for_week(self, user_id: int, week_id: int) -> list[TaskRead]:
        week = self._week_repository.get(week_id, user_id=user_id)
        if week is None:
            raise WeekNotFoundError(week_id)
        return [
            checklist_task_to_read(t)
            for t in self._task_repository.list_visible_by_week(week_id, user_id=user_id)
        ]

    def create_task(
        self,
        user_id: int,
        week_id: int,
        *,
        name: str,
        importance: Importance,
        category_id: int,
        day_of_week: int,
        detail: str | None = None,
    ) -> TaskRead:
        """Tarea circunstancial agregada directamente a la semana (no viene del
        template y no lo modifica): sirve para algo puntual de esta semana que
        no vale la pena generalizar."""
        week = self._week_repository.get(week_id, user_id=user_id)
        if week is None:
            raise WeekNotFoundError(week_id)
        if week.closed:
            raise WeekClosedError(week.id)

        category = self._category_repository.get(category_id, user_id=user_id)
        if category is None or category.status != CategoryStatus.ENABLED.value:
            raise CategoryNotFoundError(category_id)

        task = ChecklistTask(
            user_id=user_id,
            cl_week_id=week.id,
            name=name,
            day_of_week=str(day_of_week),
            importance=importance.value,
            category_id=category_id,
            detail=detail,
            status=TaskStatus.PENDING.value,
        )
        self._task_repository.add(task)
        self._task_repository.flush()
        return checklist_task_to_read(task)

    def update_status(self, user_id: int, task_id: int, status: TaskStatus) -> TaskRead:
        task = self._get_owned_open_task(user_id, task_id)

        task.status = status.value
        task.last_modified_date = datetime.now(UTC)
        self._task_repository.flush()
        return checklist_task_to_read(task)

    def update_task(
        self,
        user_id: int,
        task_id: int,
        *,
        name: str,
        importance: Importance,
        category_id: int,
        detail: str | None = None,
    ) -> TaskRead:
        """Edicion de nombre/importancia/categoria/detalle de una tarea de
        semana (modo Edit del checklist). No cambia el dia ni la semana."""
        task = self._get_owned_open_task(user_id, task_id)

        category = self._category_repository.get(category_id, user_id=user_id)
        if category is None or category.status != CategoryStatus.ENABLED.value:
            raise CategoryNotFoundError(category_id)

        task.name = name
        task.importance = importance.value
        task.category_id = category_id
        task.detail = detail
        task.last_modified_date = datetime.now(UTC)
        self._task_repository.flush()
        return checklist_task_to_read(task)

    def move_to_next_day(self, user_id: int, task_id: int) -> TaskRead:
        """Pasa la tarea al dia siguiente dentro de su misma semana (conserva
        estado y demas campos). La semana puede tener menos de 7 dias y empezar
        en cualquier dia, asi que el limite se calcula por desplazamiento desde
        first_day, no por numero de dia."""
        task = self._get_owned_open_task(user_id, task_id)
        week = self._week_repository.get(task.cl_week_id, user_id=user_id)
        assert week is not None  # ya validada en _get_owned_open_task

        day = int(task.day_of_week)
        offset = (day - week.first_day.isoweekday()) % 7
        span = (week.last_day - week.first_day).days
        if offset >= span:
            raise TaskOnLastDayError(task_id)

        task.day_of_week = str(day % 7 + 1)
        task.last_modified_date = datetime.now(UTC)
        self._task_repository.flush()
        return checklist_task_to_read(task)

    def delete_task(self, user_id: int, task_id: int) -> None:
        task = self._get_owned_open_task(user_id, task_id)
        self._task_repository.delete(task)
        self._task_repository.flush()

    def _get_owned_open_task(self, user_id: int, task_id: int) -> ChecklistTask:
        task = self._task_repository.get(task_id, user_id=user_id)
        if task is None:
            raise TaskNotFoundError(task_id)

        # La semana se busca igual para saber si esta cerrada. Que sea del
        # mismo usuario ya lo garantiza la FK compuesta de cl_week_tasks.
        week = self._week_repository.get(task.cl_week_id, user_id=user_id)
        if week is None:
            raise TaskNotFoundError(task_id)
        if week.closed:
            raise WeekClosedError(week.id)

        return task
