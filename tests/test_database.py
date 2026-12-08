
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sqlite3

import database


class TestDatabase(unittest.TestCase):

    def setUp(self):
        # Create a temporary directory for this test
        self.temp_dir = tempfile.TemporaryDirectory()

        # Create a database path inside the temporary directory
        self.test_db_path = (
            Path(self.temp_dir.name) / "test_project_design.db"
        )

        # Redirect database.py to the temporary database
        self.database_patch = patch.object(
            database,
            "DATABASE",
            str(self.test_db_path)
        )
        self.database_patch.start()

        # Initialize the test database using the real schema
        database.init_db()

    def tearDown(self):
        # Restore the original DATABASE variable
        self.database_patch.stop()

        # Delete the temporary database and directory
        self.temp_dir.cleanup()

    
    def create_test_project(self, title="Test Project"):
        connection = database.get_connection()

        try:
            cursor = connection.execute(
                "INSERT INTO projects (title) VALUES (?)",
                (title,)
            )
            connection.commit()
            return cursor.lastrowid

        finally:
            connection.close()

    def save_test_design(
        self,
        project_id,
        must_have=None,
        must_have_ids=None,
        nice_to_have=None,
        nice_have_ids=None
    ):
        database.design_project(
            project_id=project_id,
            problem="Automated test problem",
            architecture_overview="Automated test architecture",
            architecture_components=["Test component"],
            architecture_flow="Input to output",
            technologies=[],
            must_have_ids=must_have_ids or [],
            must_have=must_have or [],
            nice_have_ids=nice_have_ids or [],
            nice_to_have=nice_to_have or [],
            constraints=[],
            risks=[]
        )


    def get_project_requirements(self, project_id):
        connection = database.get_connection()

        try:
            rows = connection.execute(
                """
                SELECT id, text, type, completed, position
                FROM requirements
                WHERE project_id = ?
                ORDER BY id
                """,
                (project_id,)
            ).fetchall()

            return [tuple(row) for row in rows]

        finally:
            connection.close()


    def test_database_connection(self):
        connection = database.get_connection()

        try:
            result = connection.execute(
                "PRAGMA foreign_keys"
            ).fetchone()

            self.assertEqual(result[0], 1)

        finally:
            connection.close()

    def test_schema_created(self):
        connection = database.get_connection()

        try:
            tables = {
                row["name"]
                for row in connection.execute(
                    """
                    SELECT name
                    FROM sqlite_master
                    WHERE type = 'table'
                    """
                ).fetchall()
            }

            expected_tables = {
                "projects",
                "requirements",
                "constraints",
                "risks",
                "architecture_components",
                "architecture_technology",
                "architecture_diagrams"
            }

            self.assertTrue(
                expected_tables.issubset(tables),
                f"Missing tables: {expected_tables - tables}"
            )

        finally:
            connection.close()


    def test_requirement_completion(self):
        connection = database.get_connection()

        try:
            # Create a test project
            cursor = connection.execute(
                """
                INSERT INTO projects (title)
                VALUES (?)
                """,
                ("Automated Test Project",)
            )
            project_id = cursor.lastrowid

            # Create an incomplete requirement
            cursor = connection.execute(
                """
                INSERT INTO requirements (
                    project_id, text, type, completed, position
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    "Test requirement",
                    "must_have",
                    0,
                    0
                )
            )
            requirement_id = cursor.lastrowid
            connection.commit()

        finally:
            connection.close()

        # Mark requirement as completed
        database.update_requirement_completion(
            project_id,
            requirement_id,
            True
        )

        connection = database.get_connection()

        try:
            requirement = connection.execute(
                """
                SELECT completed
                FROM requirements
                WHERE id = ? AND project_id = ?
                """,
                (requirement_id, project_id)
            ).fetchone()

            self.assertEqual(requirement["completed"], 1)

        finally:
            connection.close()

        # Mark requirement as incomplete
        database.update_requirement_completion(
            project_id,
            requirement_id,
            False
        )

        connection = database.get_connection()

        try:
            requirement = connection.execute(
                """
                SELECT completed
                FROM requirements
                WHERE id = ? AND project_id = ?
                """,
                (requirement_id, project_id)
            ).fetchone()

            self.assertEqual(requirement["completed"], 0)

        finally:
            connection.close()
    
    def test_requirement_id_preserved_on_edit(self):
        project_id = self.create_test_project()

        # Create requirement
        self.save_test_design(
            project_id,
            must_have=["Original requirement"],
            must_have_ids=[""]
        )

        connection = database.get_connection()

        try:
            original = connection.execute(
                """
                SELECT id
                FROM requirements
                WHERE project_id = ?
                """,
                (project_id,)
            ).fetchone()

            requirement_id = original["id"]

        finally:
            connection.close()

        # Mark requirement complete
        database.update_requirement_completion(
            project_id,
            requirement_id,
            True
        )

        # Edit existing requirement
        self.save_test_design(
            project_id,
            must_have=["Updated requirement"],
            must_have_ids=[str(requirement_id)]
        )

        # Verify ID and completion preserved
        connection = database.get_connection()

        try:
            updated = connection.execute(
                """
                SELECT id, text, completed
                FROM requirements
                WHERE project_id = ?
                """,
                (project_id,)
            ).fetchone()

            self.assertEqual(updated["id"], requirement_id)
            self.assertEqual(
                updated["text"],
                "Updated requirement"
            )
            self.assertEqual(updated["completed"], 1)

        finally:
            connection.close()



    def test_duplicate_requirement_id_rejected(self):
        project_id = self.create_test_project()

        self.save_test_design(
            project_id,
            must_have=["Original requirement"],
            must_have_ids=[""]
        )

        before = self.get_project_requirements(project_id)
        requirement_id = before[0][0]

        with self.assertRaises(ValueError):
            self.save_test_design(
                project_id,
                must_have=["Changed first", "Changed second"],
                must_have_ids=[
                    str(requirement_id),
                    str(requirement_id)
                ]
            )

        after = self.get_project_requirements(project_id)
        self.assertEqual(before, after)

    def test_invalid_requirement_id_rejected(self):
        project_id = self.create_test_project()

        self.save_test_design(
            project_id,
            must_have=["Original requirement"],
            must_have_ids=[""]
        )

        before = self.get_project_requirements(project_id)

        with self.assertRaises(ValueError):
            self.save_test_design(
                project_id,
                must_have=["Modified requirement"],
                must_have_ids=["invalid-id"]
            )

        after = self.get_project_requirements(project_id)
        self.assertEqual(before, after)

    def test_cross_project_requirement_id_rejected(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        self.save_test_design(
            project_a,
            must_have=["Project A requirement"],
            must_have_ids=[""]
        )

        self.save_test_design(
            project_b,
            must_have=["Project B requirement"],
            must_have_ids=[""]
        )

        before_a = self.get_project_requirements(project_a)
        before_b = self.get_project_requirements(project_b)

        foreign_requirement_id = before_b[0][0]

        with self.assertRaises(ValueError):
            self.save_test_design(
                project_a,
                must_have=["Unauthorized modification"],
                must_have_ids=[str(foreign_requirement_id)]
            )

        after_a = self.get_project_requirements(project_a)
        after_b = self.get_project_requirements(project_b)

        self.assertEqual(before_a, after_a)
        self.assertEqual(before_b, after_b)


    def test_design_transaction_rollback(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        # Establish valid initial designs
        self.save_test_design(
            project_a,
            must_have=["Original A requirement"],
            must_have_ids=[""]
        )

        self.save_test_design(
            project_b,
            must_have=["Original B requirement"],
            must_have_ids=[""]
        )

        connection = database.get_connection()

        try:
            # Capture original project and component state
            original_project = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (project_a,)
            ).fetchone()

            original_project = tuple(original_project)

            original_components = [
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT text, position
                    FROM architecture_components
                    WHERE project_id = ?
                    ORDER BY position
                    """,
                    (project_a,)
                ).fetchall()
            ]

            foreign_requirement = connection.execute(
                """
                SELECT id
                FROM requirements
                WHERE project_id = ?
                """,
                (project_b,)
            ).fetchone()

            foreign_requirement_id = foreign_requirement["id"]

        finally:
            connection.close()

        # Trigger failure after earlier SQL updates
        with self.assertRaises(ValueError):
            database.design_project(
                project_id=project_a,
                problem="This change must roll back",
                architecture_overview="Modified architecture",
                architecture_components=["Modified component"],
                architecture_flow="Modified data flow",
                technologies=[],
                must_have_ids=[str(foreign_requirement_id)],
                must_have=["Unauthorized requirement update"],
                nice_have_ids=[],
                nice_to_have=[],
                constraints=[],
                risks=[]
            )

        # Verify the transaction was rolled back
        connection = database.get_connection()

        try:
            current_project = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (project_a,)
            ).fetchone()

            current_components = [
                tuple(row)
                for row in connection.execute(
                    """
                    SELECT text, position
                    FROM architecture_components
                    WHERE project_id = ?
                    ORDER BY position
                    """,
                    (project_a,)
                ).fetchall()
            ]

            self.assertEqual(
                tuple(current_project),
                original_project
            )

            self.assertEqual(
                current_components,
                original_components
            )

        finally:
            connection.close()


    def test_create_task(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Implement authentication",
            description="Create login functionality",
            priority="high"
        )

        connection = database.get_connection()

        try:
            task = connection.execute(
                """
                SELECT *
                FROM tasks
                WHERE id = ? AND project_id = ?
                """,
                (task_id, project_id)
            ).fetchone()

            self.assertIsNotNone(task)

            self.assertEqual(
                task["title"],
                "Implement authentication"
            )

            self.assertEqual(
                task["description"],
                "Create login functionality"
            )

            self.assertEqual(task["status"], "todo")
            self.assertEqual(task["priority"], "high")
            self.assertEqual(task["stage"], "Implementation")

        finally:
            connection.close()



    def test_get_tasks(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        # Create two tasks for Project A
        task_1 = database.create_task(
            project_id=project_a,
            title="First task"
        )

        task_2 = database.create_task(
            project_id=project_a,
            title="Second task",
            priority="high"
        )

        # Create a task for Project B
        database.create_task(
            project_id=project_b,
            title="Other project task"
        )

        tasks = database.get_tasks(project_a)

        self.assertEqual(len(tasks), 2)

        self.assertEqual(
            [task["id"] for task in tasks],
            [task_1, task_2]
        )

        self.assertEqual(
            [task["title"] for task in tasks],
            ["First task", "Second task"]
        )

        self.assertEqual(tasks[1]["priority"], "high")

        # Verify that an unknown project has no tasks
        self.assertEqual(
            database.get_tasks(999999),
            []
        )


    def test_get_task(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_id=project_a,
            title="Implement task retrieval",
            description="Retrieve one task by ID",
            priority="high"
        )

        # Retrieve from the correct project
        task = database.get_task(project_a, task_id)

        self.assertIsNotNone(task)
        self.assertEqual(task["id"], task_id)
        self.assertEqual(task["project_id"], project_a)
        self.assertEqual(
            task["title"],
            "Implement task retrieval"
        )
        self.assertEqual(task["priority"], "high")

        # Task must not be accessible through another project
        self.assertIsNone(
            database.get_task(project_b, task_id)
        )

        # Nonexistent task
        self.assertIsNone(
            database.get_task(project_a, 999999)
        )


    def test_update_task(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Original task"
        )

        # Update task details and mark complete
        result = database.update_task(
            project_id=project_id,
            task_id=task_id,
            title="Updated task",
            description="Updated description",
            status="done",
            priority="high",
            stage="Testing"
        )

        self.assertTrue(result)

        task = database.get_task(project_id, task_id)

        self.assertEqual(task["title"], "Updated task")
        self.assertEqual(
            task["description"],
            "Updated description"
        )
        self.assertEqual(task["status"], "done")
        self.assertEqual(task["priority"], "high")
        self.assertEqual(task["stage"], "Testing")
        self.assertIsNotNone(task["completed_at"])

        original_completion = task["completed_at"]

        # Editing a completed task must preserve completion time
        database.update_task(
            project_id=project_id,
            task_id=task_id,
            title="Edited completed task",
            status="done",
            priority="high",
            stage="Testing"
        )

        task = database.get_task(project_id, task_id)

        self.assertEqual(
            task["completed_at"],
            original_completion
        )

        # Reopening the task clears completion time
        database.update_task(
            project_id=project_id,
            task_id=task_id,
            title="Reopened task",
            status="in_progress"
        )

        task = database.get_task(project_id, task_id)

        self.assertEqual(task["status"], "in_progress")
        self.assertIsNone(task["completed_at"])


    def test_delete_task(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_id=project_a,
            title="Task to delete"
        )

        # Verify task exists
        self.assertIsNotNone(
            database.get_task(project_a, task_id)
        )

        # Another project cannot delete this task
        with self.assertRaises(ValueError):
            database.delete_task(project_b, task_id)

        # Original task must still exist
        self.assertIsNotNone(
            database.get_task(project_a, task_id)
        )

        # Delete using the correct project
        result = database.delete_task(project_a, task_id)

        self.assertTrue(result)

        # Verify deletion
        self.assertIsNone(
            database.get_task(project_a, task_id)
        )

        # Repeated deletion must fail
        with self.assertRaises(ValueError):
            database.delete_task(project_a, task_id)


    def test_create_task_invalid_inputs(self):
        project_id = self.create_test_project()

        invalid_cases = [
            {"title": ""},
            {"title": "   "},
            {"title": "X" * 201},
            {"title": "Valid", "description": "X" * 5001},
            {"title": "Valid", "status": "invalid"},
            {"title": "Valid", "priority": "urgent"},
            {"title": "Valid", "stage": ""},
        ]

        for case in invalid_cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    database.create_task(
                        project_id=project_id,
                        **case
                    )

        # No invalid tasks should have been inserted
        self.assertEqual(
            database.get_tasks(project_id),
            []
        )

        # Cannot create a task for a nonexistent project
        with self.assertRaises(ValueError):
            database.create_task(
                project_id=999999,
                title="Orphan task"
            )


    def test_update_task_invalid_inputs(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_id=project_a,
            title="Original task"
        )

        invalid_cases = [
            {"title": ""},
            {"title": "X" * 201},
            {"title": "Valid", "status": "invalid"},
            {"title": "Valid", "priority": "urgent"},
            {"title": "Valid", "stage": ""},
        ]

        for case in invalid_cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):
                    database.update_task(
                        project_id=project_a,
                        task_id=task_id,
                        **case
                    )

        # Another project cannot update this task
        with self.assertRaises(ValueError):
            database.update_task(
                project_id=project_b,
                task_id=task_id,
                title="Unauthorized change"
            )

        # Verify original data remains unchanged
        task = database.get_task(project_a, task_id)

        self.assertEqual(task["title"], "Original task")
        self.assertEqual(task["status"], "todo")
        self.assertEqual(task["priority"], "medium")
        self.assertIsNone(task["completed_at"])



    def test_task_requirements_schema(self):
        connection = database.get_connection()

        try:
            # Verify the junction table exists
            table = connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'task_requirements'
                """
            ).fetchone()

            self.assertIsNotNone(table)

            # Verify both foreign keys exist
            foreign_keys = connection.execute(
                "PRAGMA foreign_key_list(task_requirements)"
            ).fetchall()

            self.assertEqual(len(foreign_keys), 2)

            referenced_tables = {
                fk["table"] for fk in foreign_keys
            }

            self.assertEqual(
                referenced_tables,
                {"tasks", "requirements"}
            )

            # Verify ON DELETE CASCADE
            for fk in foreign_keys:
                self.assertEqual(
                    fk["on_delete"],
                    "CASCADE"
                )

            # Verify foreign-key enforcement is enabled
            enabled = connection.execute(
                "PRAGMA foreign_keys"
            ).fetchone()[0]

            self.assertEqual(enabled, 1)

        finally:
            connection.close()



    def test_link_task_requirement_success(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Implement authentication"
        )

        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, completed, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_id, "Secure authentication", "must_have", 0, 0)
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        database.link_task_requirement(
            project_id, task_id, requirement_id
        )

        connection = database.get_connection()
        try:
            link = connection.execute(
                """
                SELECT *
                FROM task_requirements
                WHERE task_id = ? AND requirement_id = ?
                """,
                (task_id, requirement_id)
            ).fetchone()

            self.assertIsNotNone(link)
        finally:
            connection.close()

    def test_link_task_requirement_duplicate(self):
        project_id = self.create_test_project()
        task_id = database.create_task(project_id, "Test task")

        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, completed, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_id, "Test requirement", "must_have", 0, 0)
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        database.link_task_requirement(
            project_id, task_id, requirement_id
        )

        with self.assertRaises(sqlite3.IntegrityError):
            database.link_task_requirement(
                project_id, task_id, requirement_id
            )

    def test_link_task_requirement_missing_task(self):
        project_id = self.create_test_project()

        with self.assertRaises(ValueError):
            database.link_task_requirement(
                project_id, 999999, 999999
            )

    def test_link_task_requirement_cross_project(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(project_a, "Project A task")

        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, completed, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                (project_b, "Project B requirement", "must_have", 0, 0)
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        with self.assertRaises(ValueError):
            database.link_task_requirement(
                project_a, task_id, requirement_id
            )



    def test_unlink_task_requirement(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Implement authentication"
        )

        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, completed, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    "Secure authentication",
                    "must_have",
                    0,
                    0
                )
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        database.link_task_requirement(
            project_id, task_id, requirement_id
        )

        database.unlink_task_requirement(
            project_id, task_id, requirement_id
        )

        connection = database.get_connection()
        try:
            link = connection.execute(
                """
                SELECT 1
                FROM task_requirements
                WHERE task_id = ?
                  AND requirement_id = ?
                """,
                (task_id, requirement_id)
            ).fetchone()

            requirement = connection.execute(
                "SELECT id FROM requirements WHERE id = ?",
                (requirement_id,)
            ).fetchone()

            self.assertIsNone(link)
            self.assertIsNotNone(requirement)
            self.assertIsNotNone(
                database.get_task(project_id, task_id)
            )
        finally:
            connection.close()



    def test_get_task_requirements(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Implement authentication"
        )

        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, completed, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    "Secure authentication",
                    "must_have",
                    0,
                    0
                )
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        # Initially, the task has no linked requirements.
        self.assertEqual(
            database.get_task_requirements(project_id, task_id),
            []
        )

        # Link the requirement.
        database.link_task_requirement(
            project_id,
            task_id,
            requirement_id
        )

        # Retrieve linked requirements.
        requirements = database.get_task_requirements(
            project_id,
            task_id
        )

        self.assertEqual(len(requirements), 1)
        self.assertEqual(
            requirements[0]["id"],
            requirement_id
        )
        self.assertEqual(
            requirements[0]["text"],
            "Secure authentication"
        )
        self.assertEqual(
            requirements[0]["type"],
            "must_have"
        )

        # Verify invalid task ownership is rejected.
        with self.assertRaises(ValueError):
            database.get_task_requirements(
                project_id,
                999999
            )



    def test_unlink_task_requirement_missing_link(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Test task"
        )

        # No relationship exists.
        with self.assertRaises(ValueError):
            database.unlink_task_requirement(
                project_id,
                task_id,
                999999
            )

    def test_unlink_task_requirement_cross_project(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_a,
            "Project A task"
        )

        connection = database.get_connection()
        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, completed, position)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    project_a,
                    "Project A requirement",
                    "must_have",
                    0,
                    0
                )
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        database.link_task_requirement(
            project_a,
            task_id,
            requirement_id
        )

        # Attempt to remove Project A's link using Project B.
        with self.assertRaises(ValueError):
            database.unlink_task_requirement(
                project_b,
                task_id,
                requirement_id
            )

        # The original relationship must still exist.
        requirements = database.get_task_requirements(
            project_a,
            task_id
        )

        self.assertEqual(len(requirements), 1)
        self.assertEqual(
            requirements[0]["id"],
            requirement_id
        )

    def test_link_task_requirement_missing_requirement(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Test task"
        )

        with self.assertRaises(ValueError):
            database.link_task_requirement(
                project_id,
                task_id,
                999999
            )



    def test_project_task_progress(self):
        project_id = self.create_test_project()

        # Create four tasks with different statuses.
        database.create_task(
            project_id,
            "Task 1",
            status="done"
        )

        database.create_task(
            project_id,
            "Task 2",
            status="done"
        )

        database.create_task(
            project_id,
            "Task 3",
            status="in_progress"
        )

        database.create_task(
            project_id,
            "Task 4",
            status="todo"
        )

        result = database.get_project_task_progress(
            project_id
        )

        self.assertEqual(result["total_tasks"], 4)
        self.assertEqual(result["completed_tasks"], 2)
        self.assertEqual(result["progress"], 50)


    def test_project_task_progress_no_tasks(self):
        project_id = self.create_test_project()

        result = database.get_project_task_progress(
            project_id
        )

        self.assertEqual(result["total_tasks"], 0)
        self.assertEqual(result["completed_tasks"], 0)
        self.assertEqual(result["progress"], 0)


    def test_project_task_progress_missing_project(self):
        with self.assertRaises(ValueError):
            database.get_project_task_progress(-1)


    def test_project_task_progress_isolation(self):
        project_a = self.create_test_project()
        project_b = self.create_test_project()

        # Project A: 1 of 2 tasks completed.
        database.create_task(
            project_a,
            "Task A1",
            status="done"
        )

        database.create_task(
            project_a,
            "Task A2",
            status="todo"
        )

        # Project B: 2 of 2 tasks completed.
        database.create_task(
            project_b,
            "Task B1",
            status="done"
        )

        database.create_task(
            project_b,
            "Task B2",
            status="done"
        )

        progress_a = database.get_project_task_progress(
            project_a
        )

        progress_b = database.get_project_task_progress(
            project_b
        )

        self.assertEqual(progress_a["total_tasks"], 2)
        self.assertEqual(progress_a["completed_tasks"], 1)
        self.assertEqual(progress_a["progress"], 50)

        self.assertEqual(progress_b["total_tasks"], 2)
        self.assertEqual(progress_b["completed_tasks"], 2)
        self.assertEqual(progress_b["progress"], 100)



    def test_get_tasks_filter_by_status(self):
        project_id = self.create_test_project()

        # Create tasks with different statuses.
        database.create_task(
            project_id,
            "Design database",
            status="done"
        )

        database.create_task(
            project_id,
            "Build API",
            status="in_progress"
        )

        database.create_task(
            project_id,
            "Fix authentication",
            status="blocked"
        )

        database.create_task(
            project_id,
            "Write documentation",
            status="todo"
        )

        # Retrieve only blocked tasks.
        tasks = database.get_tasks(
            project_id,
            status="blocked"
        )

        # Verify exactly one task was returned.
        self.assertEqual(len(tasks), 1)

        self.assertEqual(
            tasks[0]["title"],
            "Fix authentication"
        )

        self.assertEqual(
            tasks[0]["status"],
            "blocked"
        )

    
    def test_get_tasks_filter_by_priority(self):
        project_id = self.create_test_project()

        # Create tasks with different priorities.
        database.create_task(
            project_id,
            "Update documentation",
            priority="low"
        )

        database.create_task(
            project_id,
            "Build dashboard",
            priority="medium"
        )

        database.create_task(
            project_id,
            "Fix security vulnerability",
            priority="high"
        )

        database.create_task(
            project_id,
            "Resolve database failure",
            priority="high"
        )

        # Retrieve only high-priority tasks.
        tasks = database.get_tasks(
            project_id,
            priority="high"
        )

        # Verify exactly two tasks were returned.
        self.assertEqual(len(tasks), 2)

        # Verify every returned task has high priority.
        self.assertTrue(
            all(task["priority"] == "high" for task in tasks)
        )

        # Verify the correct tasks were returned.
        titles = {task["title"] for task in tasks}

        self.assertEqual(
            titles,
            {
                "Fix security vulnerability",
                "Resolve database failure"
            }
        )


    def test_get_tasks_filter_by_stage(self):
        project_id = self.create_test_project()

        # Create tasks across different stages.
        database.create_task(
            project_id,
            "Define requirements",
            stage="Planning"
        )

        database.create_task(
            project_id,
            "Design database schema",
            stage="Design"
        )

        database.create_task(
            project_id,
            "Build authentication system",
            stage="Implementation"
        )

        database.create_task(
            project_id,
            "Build dashboard",
            stage="Implementation"
        )

        database.create_task(
            project_id,
            "Write unit tests",
            stage="Testing"
        )

        # Retrieve only Implementation tasks.
        tasks = database.get_tasks(
            project_id,
            stage="Implementation"
        )

        # Verify exactly two tasks were returned.
        self.assertEqual(len(tasks), 2)

        # Verify every task belongs to the correct stage.
        self.assertTrue(
            all(
                task["stage"] == "Implementation"
                for task in tasks
            )
        )

        # Verify the expected tasks were returned.
        titles = {task["title"] for task in tasks}

        self.assertEqual(
            titles,
            {
                "Build authentication system",
                "Build dashboard"
            }
        )

    def test_get_tasks_combined_filters(self):
        project_id = self.create_test_project()

        # Matches all three filters.
        database.create_task(
            project_id,
            "Fix authentication bug",
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Wrong status.
        database.create_task(
            project_id,
            "Build dashboard",
            status="in_progress",
            priority="high",
            stage="Implementation"
        )

        # Wrong priority.
        database.create_task(
            project_id,
            "Fix button alignment",
            status="blocked",
            priority="low",
            stage="Implementation"
        )

        # Wrong stage.
        database.create_task(
            project_id,
            "Investigate test failure",
            status="blocked",
            priority="high",
            stage="Testing"
        )

        # Retrieve tasks matching all three filters.
        tasks = database.get_tasks(
            project_id,
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Only one task should match.
        self.assertEqual(len(tasks), 1)

        self.assertEqual(
            tasks[0]["title"],
            "Fix authentication bug"
        )

        self.assertEqual(tasks[0]["status"], "blocked")
        self.assertEqual(tasks[0]["priority"], "high")
        self.assertEqual(
            tasks[0]["stage"],
            "Implementation"
        )



    def test_get_tasks_rejects_invalid_filters(self):
        project_id = self.create_test_project()

        # Invalid status.
        with self.assertRaises(ValueError):
            database.get_tasks(
                project_id,
                status="cancelled"
            )

        # Invalid priority.
        with self.assertRaises(ValueError):
            database.get_tasks(
                project_id,
                priority="urgent"
            )

        # Empty stage.
        with self.assertRaises(ValueError):
            database.get_tasks(
                project_id,
                stage=""
            )

        # Whitespace-only stage.
        with self.assertRaises(ValueError):
            database.get_tasks(
                project_id,
                stage="   "
            )

        # Invalid stage data type.
        with self.assertRaises(ValueError):
            database.get_tasks(
                project_id,
                stage=123
            )

        
    def test_get_tasks_filter_project_isolation(self):
        # Create two independent projects.
        project_a = self.create_test_project()
        project_b = self.create_test_project()

        # Project A: matching task.
        database.create_task(
            project_a,
            "Fix authentication",
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Project A: nonmatching task.
        database.create_task(
            project_a,
            "Write documentation",
            status="todo",
            priority="low",
            stage="Planning"
        )

        # Project B: matching task with the same filters.
        database.create_task(
            project_b,
            "Fix payment processing",
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Filter Project A.
        tasks_a = database.get_tasks(
            project_a,
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Filter Project B.
        tasks_b = database.get_tasks(
            project_b,
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Verify each project returns only its own task.
        self.assertEqual(len(tasks_a), 1)
        self.assertEqual(len(tasks_b), 1)

        self.assertEqual(
            tasks_a[0]["title"],
            "Fix authentication"
        )

        self.assertEqual(
            tasks_b[0]["title"],
            "Fix payment processing"
        )

        # Explicitly verify project ownership.
        self.assertEqual(
            tasks_a[0]["project_id"],
            project_a
        )

        self.assertEqual(
            tasks_b[0]["project_id"],
            project_b
        )



    def test_get_tasks_sorting(self):   
        project_id = self.create_test_project()

        # 1. Create test tasks.
        task_data = [
            ("Zebra task", "low", "done"),
            ("alpha task", "high", "todo"),
            ("Charlie task", "medium", "blocked"),
            ("Bravo task", "high", "in_progress")
        ]

        task_ids = []

        for title, priority, status in task_data:
            task_id = database.create_task(
                project_id,
                title,
                priority=priority,
                status=status
            )

            task_ids.append(task_id)

        # 2. Assign controlled positions and timestamps.
        task_metadata = [
            (3, "2026-12-01 10:00:00", task_ids[0]),
            (1, "2026-12-03 10:00:00", task_ids[1]),
            (4, "2026-12-02 10:00:00", task_ids[2]),
            (2, "2026-12-04 10:00:00", task_ids[3])
        ]

        connection = database.get_connection()

        try:
            connection.executemany(
                """
                UPDATE tasks
                SET position = ?,
                    created_at = ?
                WHERE id = ?
                """,
                task_metadata
            )

            connection.commit()

        finally:
            connection.close()

        # 3. Define expected sorting results.
        test_cases = {
            "position": [
                "alpha task",
                "Bravo task",
                "Zebra task",
                "Charlie task"
            ],

            "priority": [
                "alpha task",
                "Bravo task",
                "Charlie task",
                "Zebra task"
            ],

            "newest": [
                "Bravo task",
                "alpha task",
                "Charlie task",
                "Zebra task"
            ],

            "oldest": [
                "Zebra task",
                "Charlie task",
                "alpha task",
                "Bravo task"
            ],

            "status": [
                "Charlie task",
                "Bravo task",
                "alpha task",
                "Zebra task"
            ],

            "title": [
                "alpha task",
                "Bravo task",
                "Charlie task",
                "Zebra task"
            ]
        }

        # 4. Verify every supported sorting option.
        for sort_by, expected_titles in test_cases.items():

            with self.subTest(sort_by=sort_by):

                tasks = database.get_tasks(
                    project_id,
                    sort_by=sort_by
                )

                actual_titles = [
                    task["title"] for task in tasks
                ]

                self.assertEqual(
                    actual_titles,
                    expected_titles
                )

        # 5. Verify default sorting.
        with self.subTest(case="Default sorting"):

            tasks = database.get_tasks(project_id)

            self.assertEqual(
                [task["title"] for task in tasks],
                test_cases["position"]
            )

        # 6. Verify invalid sorting options.
        invalid_options = [
            "invalid",
            "",
            None,
            123,
            "priority; DROP TABLE tasks; --"
        ]

        for sort_by in invalid_options:

            with self.subTest(invalid_sort=sort_by):

                with self.assertRaises(ValueError):
                    database.get_tasks(
                        project_id,
                        sort_by=sort_by
                    )

    def test_get_tasks_filtering_and_sorting(self):
        project_id = self.create_test_project()
        other_project_id = self.create_test_project()

        # 1. Create test fixtures.
        task_data = [
            ("Write documentation", "blocked", "low", "Implementation"),
            ("Fix authentication", "blocked", "high", "Implementation"),
            ("Build dashboard", "in_progress", "high", "Implementation"),
            ("Investigate errors", "blocked", "medium", "Implementation"),
            ("Fix test failures", "blocked", "high", "Testing"),
            ("Design database", "done", "medium", "Design")
        ]

        for title, status, priority, stage in task_data:
            database.create_task(
                project_id,
                title,
                status=status,
                priority=priority,
                stage=stage
            )

        # 2. Create a matching task in another project.
        database.create_task(
            other_project_id,
            "External project task",
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # 3. Define filtering and sorting scenarios.
        test_cases = [
            (
                "Status filter with priority sorting",
                {
                    "status": "blocked",
                    "sort_by": "priority"
                },
                [
                    "Fix authentication",
                    "Fix test failures",
                    "Investigate errors",
                    "Write documentation"
                ]
            ),
            (
                "Priority filter with alphabetical sorting",
                {
                    "priority": "high",
                    "sort_by": "title"
                },
                [
                    "Build dashboard",
                    "Fix authentication",
                    "Fix test failures"
                ]
            ),
            (
                "Stage filter with status sorting",
                {
                    "stage": "Implementation",
                    "sort_by": "status"
                },
                [
                    "Write documentation",
                    "Fix authentication",
                    "Investigate errors",
                    "Build dashboard"
                ]
            ),
            (
                "Combined filters with priority sorting",
                {
                    "status": "blocked",
                    "stage": "Implementation",
                    "sort_by": "priority"
                },
                [
                    "Fix authentication",
                    "Investigate errors",
                    "Write documentation"
                ]
            ),
            (
                "All filters with sorting",
                {
                    "status": "blocked",
                    "priority": "high",
                    "stage": "Implementation",
                    "sort_by": "title"
                },
                [
                    "Fix authentication"
                ]
            ),
            (
                "No matching tasks",
                {
                    "status": "done",
                    "priority": "high",
                    "sort_by": "priority"
                },
                []
            )
        ]

        # 4. Execute each scenario.
        for name, parameters, expected_titles in test_cases:

            with self.subTest(case=name):

                tasks = database.get_tasks(
                    project_id,
                    **parameters
                )

                actual_titles = [
                    task["title"] for task in tasks
                ]

                self.assertEqual(
                    actual_titles,
                    expected_titles
                )

                # Verify project isolation.
                for task in tasks:
                    self.assertEqual(
                        task["project_id"],
                        project_id
                    )




if __name__ == "__main__":
    unittest.main()
