
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import app as app_module

from io import BytesIO
from PIL import Image
from werkzeug.datastructures import FileStorage

import sqlite3
import database
from app import app


class TestRoutes(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()

        self.test_db_path = (
            Path(self.temp_dir.name) / "test_routes.db"
        )

        self.database_patch = patch.object(
            database,
            "DATABASE",
            str(self.test_db_path)
        )
        self.database_patch.start()

        database.init_db()

        app.config.update(
            TESTING=True
        )

        self.client = app.test_client()

        # Create disposable test project and requirement
        connection = database.get_connection()

        try:
            cursor = connection.execute(
                """
                INSERT INTO projects (title)
                VALUES (?)
                """,
                ("Route Test Project",)
            )
            self.project_id = cursor.lastrowid

            cursor = connection.execute(
                """
                INSERT INTO requirements (
                    project_id, text, type, completed, position
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    self.project_id,
                    "Test requirement",
                    "must_have",
                    0,
                    0
                )
            )
            self.requirement_id = cursor.lastrowid

            connection.commit()

        finally:
            connection.close()

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    def completion_url(self, project_id=None, requirement_id=None):
        if project_id is None:
            project_id = self.project_id

        if requirement_id is None:
            requirement_id = self.requirement_id

        return (
            f"/projects/{project_id}/requirements/"
            f"{requirement_id}/completion"
        )

    def get_completion_status(self):
        connection = database.get_connection()

        try:
            row = connection.execute(
                """
                SELECT completed
                FROM requirements
                WHERE id = ? AND project_id = ?
                """,
                (self.requirement_id, self.project_id)
            ).fetchone()

            return row["completed"]

        finally:
            connection.close()

    def test_dashboard_loads(self):
        response = self.client.get(
            f"/projects/{self.project_id}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            b"Route Test Project",
            response.data
        )

    def test_nonexistent_dashboard(self):
        response = self.client.get(
            "/projects/999999"
        )

        self.assertEqual(response.status_code, 404)

    def test_requirement_completion_route(self):
        response = self.client.post(
            self.completion_url(),
            json={"completed": True}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_completion_status(), 1)

        response = self.client.post(
            self.completion_url(),
            json={"completed": False}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_completion_status(), 0)

    def test_invalid_completion_payload(self):
        response = self.client.post(
            self.completion_url(),
            json={"completed": "yes"}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.get_completion_status(), 0)

    def test_cross_project_completion_rejected(self):
        other_project_id = self.project_id + 1000

        response = self.client.post(
            self.completion_url(
                project_id=other_project_id
            ),
            json={"completed": True}
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.get_completion_status(), 0)


    def test_valid_design_submission(self):
        response = self.client.post(
            f"/projects/{self.project_id}/design",
            data={
                "problem": "Automated design test",
                "architecture_system_overview": "Test architecture",
                "data_flow": "Input to output",
                "must_have_id": [str(self.requirement_id)],
                "must_have": ["Updated test requirement"],
                "nice_have_id": [],
                "nice_have": [],
                "constraints": [],
                "component": ["Test component"],
                "risks": [],
                "technology_name": [],
                "technology_reason": [],
                "technology_alternative": [],
                "technology_tradeoff": []
            },
            follow_redirects=False
        )

        self.assertEqual(response.status_code, 302)

        connection = database.get_connection()

        try:
            project = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (self.project_id,)
            ).fetchone()

            requirement = connection.execute(
                """
                SELECT id, text
                FROM requirements
                WHERE id = ? AND project_id = ?
                """,
                (self.requirement_id, self.project_id)
            ).fetchone()

            self.assertEqual(
                project["problem"],
                "Automated design test"
            )

            self.assertEqual(
                project["architecture"],
                "Test architecture"
            )

            self.assertEqual(
                project["architecture_flow"],
                "Input to output"
            )

            self.assertEqual(
                requirement["id"],
                self.requirement_id
            )

            self.assertEqual(
                requirement["text"],
                "Updated test requirement"
            )

        finally:
            connection.close()


    def test_invalid_design_submission(self):
        # Capture the existing project state
        connection = database.get_connection()

        try:
            original = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (self.project_id,)
            ).fetchone()

            original_state = tuple(original)

        finally:
            connection.close()

        # Submit an invalid design
        response = self.client.post(
            f"/projects/{self.project_id}/design",
            data={
                "problem": "X" * 5001,
                "architecture_system_overview": "Test architecture",
                "data_flow": "Input to output",
                "must_have_id": [str(self.requirement_id)],
                "must_have": ["Test requirement"],
                "nice_have_id": [],
                "nice_have": [],
                "constraints": [],
                "component": ["Test component"],
                "risks": [],
                "technology_name": [],
                "technology_reason": [],
                "technology_alternative": [],
                "technology_tradeoff": []
            },
            follow_redirects=False
        )

        # Invalid submissions must be rejected
        self.assertEqual(response.status_code, 400)

        # Verify no project changes persisted
        connection = database.get_connection()

        try:
            current = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (self.project_id,)
            ).fetchone()

            self.assertEqual(
                tuple(current),
                original_state
            )

        finally:
            connection.close()


    def test_diagram_deletion(self):
        # Use a disposable upload directory
        upload_folder = Path(self.temp_dir.name) / "uploads"
        project_folder = upload_folder / f"project_{self.project_id}"
        project_folder.mkdir(parents=True)

        stored_filename = "test_diagram.png"
        file_path = project_folder / stored_filename
        file_path.write_bytes(b"temporary test image")

        # Create the matching SQLite record
        connection = database.get_connection()

        try:
            cursor = connection.execute(
                """
                INSERT INTO architecture_diagrams (
                    project_id,
                    original_filename,
                    stored_filename,
                    file_path
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    self.project_id,
                    "test_diagram.png",
                    stored_filename,
                    str(file_path)
                )
            )

            diagram_id = cursor.lastrowid
            connection.commit()

        finally:
            connection.close()

        # Patch the upload folder for this request
        with patch.object(
            app_module,
            "UPLOAD_FOLDER",
            upload_folder
        ):
            response = self.client.post(
                f"/projects/{self.project_id}/diagrams/"
                f"{diagram_id}/delete",
                follow_redirects=False
            )

        # Successful deletion redirects to Design
        self.assertEqual(response.status_code, 302)

        # Physical file should be removed
        self.assertFalse(file_path.exists())

        # SQLite record should also be removed
        connection = database.get_connection()

        try:
            diagram = connection.execute(
                """
                SELECT id
                FROM architecture_diagrams
                WHERE id = ? AND project_id = ?
                """,
                (diagram_id, self.project_id)
            ).fetchone()

            self.assertIsNone(diagram)

        finally:
            connection.close()


    def test_valid_diagram_file_save(self):
        # Create a temporary upload directory
        upload_folder = Path(self.temp_dir.name) / "uploads"

        # Generate a real PNG image in memory
        image_buffer = BytesIO()

        image = Image.new("RGB", (10, 10), "white")
        image.save(image_buffer, format="PNG")
        image_buffer.seek(0)

        uploaded_file = FileStorage(
            stream=image_buffer,
            filename="architecture.png",
            content_type="image/png"
        )

        # Redirect file storage to our temporary directory
        with patch.object(
            app_module,
            "UPLOAD_FOLDER",
            upload_folder
        ):
            result = app_module.save_architecture_diagram(
                uploaded_file,
                self.project_id
            )

        # Verify returned metadata
        self.assertIsNotNone(result)
        self.assertEqual(
            result["original_filename"],
            "architecture.png"
        )

        self.assertTrue(
            result["stored_filename"].endswith(".png")
        )

        # Verify the physical file exists
        saved_file = (
            upload_folder
            / f"project_{self.project_id}"
            / result["stored_filename"]
        )

        self.assertTrue(saved_file.is_file())

        # Verify the saved file is a valid PNG
        with Image.open(saved_file) as saved_image:
            self.assertEqual(saved_image.format, "PNG")
            self.assertEqual(saved_image.size, (10, 10))


    def test_invalid_diagram_file_rejected(self):
        upload_folder = Path(self.temp_dir.name) / "uploads"

        # PNG filename, but the contents are not an image
        uploaded_file = FileStorage(
            stream=BytesIO(b"This is not a real PNG image"),
            filename="invalid.png",
            content_type="image/png"
        )

        with patch.object(
            app_module,
            "UPLOAD_FOLDER",
            upload_folder
        ):
            with self.assertRaises(ValueError):
                app_module.save_architecture_diagram(
                    uploaded_file,
                    self.project_id
                )

        # No physical file should have been created
        project_folder = (
            upload_folder / f"project_{self.project_id}"
        )

        if project_folder.exists():
            self.assertEqual(
                list(project_folder.iterdir()),
                []
            )


    def test_diagram_upload_transaction(self):
        upload_folder = Path(self.temp_dir.name) / "uploads"

        # Generate a valid PNG in memory
        image_buffer = BytesIO()
        image = Image.new("RGB", (10, 10), "white")
        image.save(image_buffer, format="PNG")
        image_buffer.seek(0)

        # Submit through the actual Flask route
        with patch.object(
            app_module,
            "UPLOAD_FOLDER",
            upload_folder
        ):
            response = self.client.post(
                f"/projects/{self.project_id}/design",
                data={
                    "problem": "Diagram upload test",
                    "architecture_system_overview": "Test architecture",
                    "data_flow": "Input to output",
                    "must_have_id": [str(self.requirement_id)],
                    "must_have": ["Test requirement"],
                    "component": ["Test component"],
                    "architecture_diagram": (
                        image_buffer,
                        "architecture.png"
                    )
                },
                content_type="multipart/form-data",
                follow_redirects=False
            )

        self.assertEqual(response.status_code, 302)

        # Check the SQLite record
        connection = database.get_connection()

        try:
            diagrams = connection.execute(
                """
                SELECT original_filename,
                       stored_filename,
                       file_path
                FROM architecture_diagrams
                WHERE project_id = ?
                """,
                (self.project_id,)
            ).fetchall()

            self.assertEqual(len(diagrams), 1)

            diagram = diagrams[0]

            self.assertEqual(
                diagram["original_filename"],
                "architecture.png"
            )

            # Check the physical file
            saved_file = (
                upload_folder / diagram["file_path"]
            )

            self.assertTrue(saved_file.is_file())

            with Image.open(saved_file) as saved_image:
                self.assertEqual(saved_image.format, "PNG")

        finally:
            connection.close()

    
    def test_diagram_upload_rollback_cleanup(self):
        upload_folder = Path(self.temp_dir.name) / "uploads"

        # Generate valid PNG
        image_buffer = BytesIO()
        image = Image.new("RGB", (10, 10), "white")
        image.save(image_buffer, format="PNG")
        image_buffer.seek(0)

        # Capture the original project state
        connection = database.get_connection()

        try:
            original = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (self.project_id,)
            ).fetchone()

            original_state = tuple(original)

        finally:
            connection.close()

        # Force a database failure after file save
        with (
            patch.object(
                app_module,
                "UPLOAD_FOLDER",
                upload_folder
            ),
            patch.object(
                app_module,
                "add_architecture_diagram",
                side_effect=RuntimeError("Simulated database failure")
            )
        ):
            response = self.client.post(
                f"/projects/{self.project_id}/design",
                data={
                    "problem": "Should be rolled back",
                    "architecture_system_overview": "Changed architecture",
                    "data_flow": "Changed flow",
                    "must_have_id": [str(self.requirement_id)],
                    "must_have": ["Test requirement"],
                    "component": ["Changed component"],
                    "architecture_diagram": (
                        image_buffer,
                        "architecture.png"
                    )
                },
                content_type="multipart/form-data",
                follow_redirects=False
            )

        # Flask handles unexpected failure
        self.assertEqual(response.status_code, 500)

        # Verify project changes were rolled back
        connection = database.get_connection()

        try:
            current = connection.execute(
                """
                SELECT problem, architecture, architecture_flow
                FROM projects
                WHERE id = ?
                """,
                (self.project_id,)
            ).fetchone()

            self.assertEqual(
                tuple(current),
                original_state
            )

            diagram_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM architecture_diagrams
                WHERE project_id = ?
                """,
                (self.project_id,)
            ).fetchone()[0]

            self.assertEqual(diagram_count, 0)

        finally:
            connection.close()

        # Verify uploaded file was removed
        project_folder = (
            upload_folder / f"project_{self.project_id}"
        )

        if project_folder.exists():
            self.assertEqual(
                list(project_folder.iterdir()),
                []
            )


    def create_test_project(self, title="Test Project"):
        connection = database.get_connection()

        try:
            cursor = connection.execute(
                """
                INSERT INTO projects (title)
                VALUES (?)
                """,
                (title,)
            )

            connection.commit()
            return cursor.lastrowid

        finally:
            connection.close()


    def test_execution_page(self):
        project_id = self.create_test_project()

        # Create a task for the project
        database.create_task(
            project_id=project_id,
            title="Implement execution page",
            priority="high"
        )

        # Request the execution page
        response = self.client.get(
            f"/projects/{project_id}/execution"
        )

        self.assertEqual(response.status_code, 200)

        # Verify project and task information appears
        self.assertIn(
            b"Implement execution page",
            response.data
        )

        self.assertIn(
            b"high",
            response.data
        )

        # Verify nonexistent projects return 404
        response = self.client.get(
            "/projects/999999/execution"
        )

        self.assertEqual(response.status_code, 404)


    def test_create_task_route(self):
        project_id = self.create_test_project()

        response = self.client.post(
            f"/projects/{project_id}/tasks/new",
            data={
                "title": "Configure monitoring",
                "description": "Monitor system resources",
                "priority": "high",
                "stage": "Implementation"
            },
            follow_redirects=False
        )

        # Successful creation redirects to Execution
        self.assertEqual(response.status_code, 302)
        self.assertIn(
            f"/projects/{project_id}/execution",
            response.headers["Location"]
        )

        # Verify actual database persistence
        tasks = database.get_tasks(project_id)

        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["title"], "Configure monitoring")
        self.assertEqual(tasks[0]["description"], "Monitor system resources")
        self.assertEqual(tasks[0]["priority"], "high")
        self.assertEqual(tasks[0]["status"], "todo")
        self.assertEqual(tasks[0]["stage"], "Implementation")

    def test_create_task_route_invalid_input(self):
        project_id = self.create_test_project()

        response = self.client.post(
            f"/projects/{project_id}/tasks/new",
            data={
                "title": "",
                "priority": "high",
                "stage": "Implementation"
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(database.get_tasks(project_id), [])

    def test_create_task_route_missing_project(self):
        response = self.client.post(
            "/projects/999999/tasks/new",
            data={
                "title": "Orphan task",
                "priority": "medium",
                "stage": "Implementation"
            }
        )

        # Current route converts database ValueError to HTTP 400
        self.assertEqual(response.status_code, 404)


    
    def test_update_task_status_route(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Test status updates"
        )

        url = f"/projects/{project_id}/tasks/{task_id}/status"

        response = self.client.post(
            url,
            data={"status": "done"}
        )

        self.assertEqual(response.status_code, 302)

        task = database.get_task(project_id, task_id)
        self.assertEqual(task["status"], "done")
        self.assertIsNotNone(task["completed_at"])

        # Reopen completed task
        response = self.client.post(
            url,
            data={"status": "in_progress"}
        )

        self.assertEqual(response.status_code, 302)

        task = database.get_task(project_id, task_id)
        self.assertEqual(task["status"], "in_progress")
        self.assertIsNone(task["completed_at"])

    def test_update_task_status_invalid(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Protected task"
        )

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/status",
            data={"status": "invalid"}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            database.get_task(project_id, task_id)["status"],
            "todo"
        )

    def test_update_task_status_wrong_project(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_id=project_a,
            title="Project A task"
        )

        response = self.client.post(
            f"/projects/{project_b}/tasks/{task_id}/status",
            data={"status": "done"}
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            database.get_task(project_a, task_id)["status"],
            "todo"
        )



    def test_edit_task_get(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Original task",
            description="Original description",
            priority="high",
            stage="Testing"
        )

        response = self.client.get(
            f"/projects/{project_id}/tasks/{task_id}/edit"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Original task", response.data)
        self.assertIn(b"Original description", response.data)
        self.assertIn(b"Testing", response.data)

    def test_edit_task_post(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Original task"
        )

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/edit",
            data={
                "title": "Updated task",
                "description": "Updated description",
                "priority": "high",
                "stage": "Documentation"
            }
        )

        self.assertEqual(response.status_code, 302)

        task = database.get_task(project_id, task_id)

        self.assertEqual(task["title"], "Updated task")
        self.assertEqual(
            task["description"],
            "Updated description"
        )
        self.assertEqual(task["priority"], "high")
        self.assertEqual(task["stage"], "Documentation")
        self.assertEqual(task["status"], "todo")

        # Editing must not create duplicate tasks.
        self.assertEqual(
            len(database.get_tasks(project_id)),
            1
        )

    
    def test_edit_completed_task_preserves_completion(self):
        # 1. Create a test project
        project_id = self.create_test_project()

        # 2. Create a task
        task_id = database.create_task(
            project_id=project_id,
            title="Completed task"
        )

        # 3. Mark the task as completed
        database.update_task(
            project_id=project_id,
            task_id=task_id,
            title="Completed task",
            description="",
            status="done",
            priority="medium",
            stage="Implementation"
        )

        # 4. Record original completion timestamp
        original = database.get_task(project_id, task_id)
        original_completed_at = original["completed_at"]

        self.assertEqual(original["status"], "done")
        self.assertIsNotNone(original_completed_at)

        # 5. Edit the completed task through Flask
        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/edit",
            data={
                "title": "Edited completed task",
                "description": "Updated documentation",
                "priority": "low",
                "stage": "Documentation"
            }
        )

        self.assertEqual(response.status_code, 302)

        # 6. Verify changes and completion history
        updated = database.get_task(project_id, task_id)

        self.assertEqual(
            updated["title"],
            "Edited completed task"
        )
        self.assertEqual(updated["status"], "done")
        self.assertEqual(
            updated["completed_at"],
            original_completed_at
        )


    def test_edit_task_invalid_input(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id=project_id,
            title="Valid task"
        )

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/edit",
            data={
                "title": "",
                "description": "Invalid submission",
                "priority": "high",
                "stage": "Testing"
            }
        )

        self.assertEqual(response.status_code, 400)

        task = database.get_task(project_id, task_id)

        # Invalid updates must not modify stored data.
        self.assertEqual(task["title"], "Valid task")
        self.assertEqual(task["description"], "")

    def test_edit_task_wrong_project(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_id=project_a,
            title="Project A task"
        )

        url = f"/projects/{project_b}/tasks/{task_id}/edit"

        get_response = self.client.get(url)

        self.assertEqual(get_response.status_code, 404)

        post_response = self.client.post(
            url,
            data={
                "title": "Unauthorized edit",
                "description": "",
                "priority": "high",
                "stage": "Implementation"
            }
        )

        self.assertEqual(post_response.status_code, 404)

        task = database.get_task(project_a, task_id)

        self.assertEqual(task["title"], "Project A task")


    def test_create_completed_task_sets_timestamp(self):
        task_id = database.create_task(
            project_id=self.project_id,
            title="Already completed",
            status="done"
        )

        task = database.get_task(self.project_id, task_id)

        self.assertEqual(task["status"], "done")
        self.assertIsNotNone(task["completed_at"])


    def test_delete_task_route(self):
        project_id = self.create_test_project()
        task_id = database.create_task(
            project_id=project_id,
            title="Task to delete"
        )

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/delete"
        )

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(database.get_task(project_id, task_id))

    def test_delete_task_nonexistent(self):
        project_id = self.create_test_project()

        response = self.client.post(
            f"/projects/{project_id}/tasks/999999/delete"
        )

        self.assertEqual(response.status_code, 404)

    def test_delete_task_wrong_project(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_id=project_a,
            title="Protected task"
        )

        response = self.client.post(
            f"/projects/{project_b}/tasks/{task_id}/delete"
        )

        self.assertEqual(response.status_code, 404)
        self.assertIsNotNone(database.get_task(project_a, task_id))

    def test_delete_task_get_rejected(self):
        project_id = self.create_test_project()
        task_id = database.create_task(
            project_id=project_id,
            title="Protected from GET"
        )

        response = self.client.get(
            f"/projects/{project_id}/tasks/{task_id}/delete"
        )

        self.assertEqual(response.status_code, 405)
        self.assertIsNotNone(database.get_task(project_id, task_id))



    def test_link_task_requirement_route(self):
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

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/requirements",
            data={"requirement_id": str(requirement_id)}
        )

        self.assertEqual(response.status_code, 302)

        requirements = database.get_task_requirements(
            project_id,
            task_id
        )

        self.assertEqual(len(requirements), 1)
        self.assertEqual(
            requirements[0]["id"],
            requirement_id
        )



    def test_link_task_requirement_invalid_id(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Test task"
        )

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/requirements",
            data={"requirement_id": "invalid"}
        )

        self.assertEqual(response.status_code, 400)

        self.assertEqual(
            database.get_task_requirements(project_id, task_id),
            []
        )


    def test_link_task_requirement_duplicate_route(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Test task"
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

        url = (
            f"/projects/{project_id}/tasks/"
            f"{task_id}/requirements"
        )

        first_response = self.client.post(
            url,
            data={"requirement_id": str(requirement_id)}
        )

        second_response = self.client.post(
            url,
            data={"requirement_id": str(requirement_id)}
        )

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 409)

        self.assertEqual(
            len(database.get_task_requirements(project_id, task_id)),
            1
        )


    def test_link_task_requirement_cross_project_route(self):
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
                    project_b,
                    "Project B requirement",
                    "must_have",
                    0,
                    0
                )
            )
            requirement_id = cursor.lastrowid
            connection.commit()
        finally:
            connection.close()

        response = self.client.post(
            f"/projects/{project_a}/tasks/{task_id}/requirements",
            data={"requirement_id": str(requirement_id)}
        )

        self.assertEqual(response.status_code, 404)

        self.assertEqual(
            database.get_task_requirements(project_a, task_id),
            []
        )


    def test_unlink_task_requirement_route(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id,
            "Test task"
        )

        # Create requirement.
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

        # 1. Create the relationship.
        database.link_task_requirement(
            project_id,
            task_id,
            requirement_id
        )

        # 2. Verify the relationship exists.
        linked = database.get_task_requirements(
            project_id,
            task_id
        )

        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]["id"], requirement_id)

        # 3. Unlink through the Flask route.
        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}"
            f"/requirements/{requirement_id}/delete"
        )

        self.assertEqual(response.status_code, 302)

        # 4. Verify the relationship was removed.
        linked = database.get_task_requirements(
            project_id,
            task_id
        )

        self.assertEqual(len(linked), 0)

        # 5. Verify the task still exists.
        self.assertIsNotNone(
            database.get_task(project_id, task_id)
        )

        # 6. Verify the requirement still exists.
        connection = database.get_connection()

        try:
            requirement = connection.execute(
                """
                SELECT id
                FROM requirements
                WHERE id = ?
                """,
                (requirement_id,)
            ).fetchone()

            self.assertIsNotNone(requirement)

        finally:
            connection.close()


    def test_unlink_task_requirement_missing_link(self):
        project_id = self.create_test_project()
        task_id = database.create_task(
            project_id, "Test task"
        )

        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}"
            "/requirements/999999/delete"
        )

        self.assertEqual(response.status_code, 404)



    def test_unlink_task_requirement_cross_project_route(self):
        project_a = self.create_test_project("Project A")
        project_b = self.create_test_project("Project B")

        task_id = database.create_task(
            project_a, "Project A task"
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
            project_a, task_id, requirement_id
        )

        response = self.client.post(
            f"/projects/{project_b}/tasks/{task_id}"
            f"/requirements/{requirement_id}/delete"
        )

        self.assertEqual(response.status_code, 404)

        # Original relationship must remain intact.
        requirements = database.get_task_requirements(
            project_a, task_id
        )

        self.assertEqual(len(requirements), 1)
        self.assertEqual(
            requirements[0]["id"],
            requirement_id
        )



    def test_unlink_task_requirement_get_rejected(self):
        project_id = self.create_test_project()

        task_id = database.create_task(
            project_id, "Test task"
        )

        response = self.client.get(
            f"/projects/{project_id}/tasks/{task_id}"
            "/requirements/999999/delete"
        )

        self.assertEqual(response.status_code, 405)


    
    def test_execution_displays_linked_requirements(self):
        project_id = self.create_test_project()

        # Create a task.
        task_id = database.create_task(
            project_id,
            "Implement authentication"
        )

        # Create a requirement for the project.
        connection = database.get_connection()

        try:
            cursor = connection.execute(
                """
                INSERT INTO requirements (
                    project_id,
                    text,
                    type,
                    position
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    project_id,
                    "Secure user authentication",
                    "must_have",
                    0
                )
            )

            requirement_id = cursor.lastrowid
            connection.commit()

        finally:
            connection.close()

        # Link the task and requirement.
        database.link_task_requirement(
            project_id,
            task_id,
            requirement_id
        )

        # Request the Execution page.
        response = self.client.get(
            f"/projects/{project_id}/execution"
        )

        # Verify successful rendering.
        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # Task and requirement should both appear.
        self.assertIn(
            "Implement authentication",
            html
        )

        self.assertIn(
            "Secure user authentication",
            html
        )

        # Verify the Unlink form points to the correct endpoint.
        self.assertIn(
            f"/projects/{project_id}/tasks/{task_id}"
            f"/requirements/{requirement_id}/delete",
            html
        )

    
    def test_execution_filters_linked_requirements(self):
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
                    (project_id, text, type, position)
                VALUES (?, ?, ?, ?)
                """,
                (project_id, "Password hashing", "must_have", 0)
            )
            linked_id = cursor.lastrowid

            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, position)
                VALUES (?, ?, ?, ?)
                """,
                (project_id, "Session management", "must_have", 1)
            )
            available_id = cursor.lastrowid

            connection.commit()

        finally:
            connection.close()

        database.link_task_requirement(
            project_id,
            task_id,
            linked_id
        )

        response = self.client.get(
            f"/projects/{project_id}/execution"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # The linked requirement should be displayed.
        self.assertIn("Password hashing", html)

        # The linked requirement must not be selectable again.
        self.assertNotIn(
            f'<option value="{linked_id}">',
            html
        )

        # The unlinked requirement must remain selectable.
        self.assertIn(
            f'<option value="{available_id}">',
            html
        )


    def test_execution_requirements_project_isolation(self):
        # Create two independent projects.
        project_a = self.create_test_project()
        project_b = self.create_test_project()

        # Create a task belonging to Project A.
        task_id = database.create_task(
            project_a,
            "Implement authentication"
        )

        connection = database.get_connection()

        try:
            # Requirement belonging to Project A.
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, position)
                VALUES (?, ?, ?, ?)
                """,
                (
                    project_a,
                    "Project A authentication",
                    "must_have",
                    0
                )
            )
            requirement_a_id = cursor.lastrowid

            # Requirement belonging to Project B.
            cursor = connection.execute(
                """
                INSERT INTO requirements
                    (project_id, text, type, position)
                VALUES (?, ?, ?, ?)
                """,
                (
                    project_b,
                    "Project B authentication",
                    "must_have",
                    0
                )
            )
            requirement_b_id = cursor.lastrowid

            connection.commit()

        finally:
            connection.close()

        # Request Project A's Execution page.
        response = self.client.get(
            f"/projects/{project_a}/execution"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # Project A's requirement must be available.
        self.assertIn(
            f'<option value="{requirement_a_id}">',
            html
        )

        self.assertIn(
            "Project A authentication",
            html
        )

        # Project B's requirement must not appear.
        self.assertNotIn(
            f'<option value="{requirement_b_id}">',
            html
        )

        self.assertNotIn(
            "Project B authentication",
            html
        )

        # Confirm Project A's task appears.
        self.assertIn(
            "Implement authentication",
            html
        )



    def test_execution_displays_task_progress(self):
        project_id = self.create_test_project()

        # Create four tasks: two completed.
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
            status="todo"
        )

        database.create_task(
            project_id,
            "Task 4",
            status="in_progress"
        )

        # Request the Execution page.
        response = self.client.get(
            f"/projects/{project_id}/execution"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # Verify calculated progress is rendered.
        self.assertIn("Task Completion", html)
        self.assertIn("50%", html)
        self.assertIn("2 of", " ".join(html.split()))
        self.assertIn("4 tasks completed", " ".join(html.split()))

        # Verify the Bootstrap progress bar.
        self.assertIn('aria-valuenow="50"', html)
        self.assertIn("width: 50%;", html)



    def test_execution_progress_updates_after_status_change(self):
        project_id = self.create_test_project()

        # Create two incomplete tasks.
        task_id = database.create_task(
            project_id,
            "Implement authentication",
            status="todo"
        )

        database.create_task(
            project_id,
            "Write documentation",
            status="todo"
        )

        url = f"/projects/{project_id}/execution"

        # 1. Initially: 0 of 2 tasks completed.
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        self.assertIn('aria-valuenow="0"', html)
        self.assertIn("0 of 2 tasks completed", " ".join(html.split()))

        # 2. Update one task through the Flask endpoint.
        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/status",
            data={"status": "done"},
            follow_redirects=True
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # 3. Progress should now be 50%.
        self.assertIn('aria-valuenow="50"', html)
        self.assertIn("1 of 2 tasks completed", " ".join(html.split()))

        # 4. Change the task back to todo.
        response = self.client.post(
            f"/projects/{project_id}/tasks/{task_id}/status",
            data={"status": "todo"},
            follow_redirects=True
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # 5. Progress should return to 0%.
        self.assertIn('aria-valuenow="0"', html)
        self.assertIn("0 of 2 tasks completed", " ".join(html.split()))


        
    def test_dashboard_displays_task_progress(self):
        project_id = self.create_test_project()

        # Create four tasks with different statuses.
        database.create_task(
            project_id,
            "Implement authentication",
            status="done"
        )

        database.create_task(
            project_id,
            "Build dashboard",
            status="done"
        )

        database.create_task(
            project_id,
            "Write documentation",
            status="todo"
        )

        database.create_task(
            project_id,
            "Test application",
            status="in_progress"
        )

        # Request the project dashboard.
        response = self.client.get(
            f"/projects/{project_id}"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)
        normalized_html = " ".join(html.split())

        # Verify task completion data.
        self.assertIn("Task Completion", html)
        self.assertIn("2 of 4 tasks completed", normalized_html)

        # Verify the calculated percentage.
        self.assertIn('aria-valuenow="50"', html)
        self.assertIn("width: 50%;", html)

        # Verify the Manage Tasks link.
        self.assertIn(
            f'/projects/{project_id}/execution',
            html
        )


        
    def test_dashboard_task_progress_project_isolation(self):
        # Create two independent projects.
        project_a = self.create_test_project()
        project_b = self.create_test_project()

        # Project A: 1 of 2 tasks completed (50%).
        database.create_task(
            project_a,
            "Implement authentication",
            status="done"
        )

        database.create_task(
            project_a,
            "Write tests",
            status="todo"
        )

        # Project B: 2 of 2 tasks completed (100%).
        database.create_task(
            project_b,
            "Build API",
            status="done"
        )

        database.create_task(
            project_b,
            "Write documentation",
            status="done"
        )

        # Request both dashboards.
        response_a = self.client.get(
            f"/projects/{project_a}"
        )

        response_b = self.client.get(
            f"/projects/{project_b}"
        )

        self.assertEqual(response_a.status_code, 200)
        self.assertEqual(response_b.status_code, 200)

        html_a = " ".join(
            response_a.get_data(as_text=True).split()
        )

        html_b = " ".join(
            response_b.get_data(as_text=True).split()
        )

        # Project A must display 50%.
        self.assertIn("1 of 2 tasks completed", html_a)
        self.assertIn('aria-valuenow="50"', html_a)

        # Project B must display 100%.
        self.assertIn("2 of 2 tasks completed", html_b)
        self.assertIn('aria-valuenow="100"', html_b)

        # Verify that Project A does not display B's progress.
        self.assertNotIn('aria-valuenow="100"', html_a)

        # Verify that Project B does not display A's progress.
        self.assertNotIn('aria-valuenow="50"', html_b)



    def test_dashboard_task_progress_no_tasks(self):
        # Create a project without any tasks.
        project_id = self.create_test_project()

        # Request the project dashboard.
        response = self.client.get(
            f"/projects/{project_id}"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)
        normalized_html = " ".join(html.split())

        # Verify zero-task progress.
        self.assertIn("Task Completion", html)
        self.assertIn(
            "0 of 0 tasks completed",
            normalized_html
        )

        # Verify the progress bar is empty.
        self.assertIn(
            'aria-valuenow="0"',
            html
        )

        self.assertIn(
            "width: 0%;",
            html
        )

        # Verify task management remains accessible.
        self.assertIn(
            f"/projects/{project_id}/execution",
            html
        )


    def test_execution_filters_tasks_by_priority(self):
        project_id = self.create_test_project()

        # Create tasks with different priorities.
        database.create_task(
            project_id,
            "Fix security vulnerability",
            priority="high"
        )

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

        # Request the Execution page with a priority filter.
        response = self.client.get(
            f"/projects/{project_id}/execution?priority=high"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)

        # The matching task must appear.
        self.assertIn(
            "Fix security vulnerability",
            html
        )

        # Nonmatching tasks must be excluded.
        self.assertNotIn(
            "Update documentation",
            html
        )

        self.assertNotIn(
            "Build dashboard",
            html
        )

        # Overall task progress should remain visible.
        self.assertIn(
            "0 of 3 tasks completed",
            " ".join(html.split())
        )


    def test_execution_filters_tasks_by_status(self):
        project_id = self.create_test_project()

        # Create tasks with different statuses.
        database.create_task(
            project_id,
            "Design database schema",
            status="done"
        )

        database.create_task(
            project_id,
            "Implement authentication",
            status="in_progress"
        )

        database.create_task(
            project_id,
            "Resolve connection failure",
            status="blocked"
        )

        database.create_task(
            project_id,
            "Write documentation",
            status="todo"
        )

        # Request only blocked tasks.
        response = self.client.get(
            f"/projects/{project_id}/execution?status=blocked"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)
        normalized_html = " ".join(html.split())

        # Verify the matching task appears.
        self.assertIn("Resolve connection failure", html)

        # Verify nonmatching tasks are excluded.
        self.assertNotIn("Design database schema", html)
        self.assertNotIn("Implement authentication", html)
        self.assertNotIn("Write documentation", html)

        # Verify overall task progress remains unchanged.
        self.assertIn(
            "1 of 4 tasks completed",
            normalized_html
        )

        self.assertIn('aria-valuenow="25"', html)


    def test_execution_filters_tasks_by_stage(self):
        project_id = self.create_test_project()

        # Create tasks across different project stages.
        database.create_task(
            project_id,
            "Define project requirements",
            stage="Planning"
        )

        database.create_task(
            project_id,
            "Design database schema",
            stage="Design"
        )

        database.create_task(
            project_id,
            "Implement authentication",
            stage="Implementation"
        )

        database.create_task(
            project_id,
            "Build application dashboard",
            stage="Implementation"
        )

        database.create_task(
            project_id,
            "Verify database integrity",
            stage="Testing"
        )

        # Request only Implementation tasks.
        response = self.client.get(
            f"/projects/{project_id}/execution?stage=Implementation"
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)
        normalized_html = " ".join(html.split())

        # Verify matching tasks appear.
        self.assertIn("Implement authentication", html)
        self.assertIn("Build application dashboard", html)

        # Verify nonmatching tasks are excluded.
        self.assertNotIn("Define project requirements", html)
        self.assertNotIn("Design database schema", html)
        self.assertNotIn("Verify database integrity", html)

        # Verify progress still includes all project tasks.
        self.assertIn(
            "0 of 5 tasks completed",
            normalized_html
        )


    def test_execution_combined_task_filters(self):
        project_id = self.create_test_project()

        # Matches all three filters.
        database.create_task(
            project_id,
            "Fix authentication bug",
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        # Incorrect status.
        database.create_task(
            project_id,
            "Build dashboard",
            status="in_progress",
            priority="high",
            stage="Implementation"
        )

        # Incorrect priority.
        database.create_task(
            project_id,
            "Fix button alignment",
            status="blocked",
            priority="low",
            stage="Implementation"
        )

        # Incorrect stage.
        database.create_task(
            project_id,
            "Investigate test failure",
            status="blocked",
            priority="high",
            stage="Testing"
        )

        # Request tasks using all three filters.
        response = self.client.get(
            f"/projects/{project_id}/execution",
            query_string={
                "status": "blocked",
                "priority": "high",
                "stage": "Implementation"
            }
        )

        self.assertEqual(response.status_code, 200)

        html = response.get_data(as_text=True)
        normalized_html = " ".join(html.split())

        # Verify the matching task appears.
        self.assertIn("Fix authentication bug", html)

        # Verify nonmatching tasks are excluded.
        self.assertNotIn("Build dashboard", html)
        self.assertNotIn("Fix button alignment", html)
        self.assertNotIn("Investigate test failure", html)

        # Verify overall progress remains unfiltered.
        self.assertIn(
            "0 of 4 tasks completed",
            normalized_html
        )


    def test_execution_task_filtering(self):
        project_id = self.create_test_project()
        other_project_id = self.create_test_project()

        # 1. Create reusable test data.
        task_data = [
            {
                "title": "Fix authentication bug",
                "status": "blocked",
                "priority": "high",
                "stage": "Implementation"
            },
            {
                "title": "Build dashboard",
                "status": "in_progress",
                "priority": "high",
                "stage": "Implementation"
            },
            {
                "title": "Fix button alignment",
                "status": "blocked",
                "priority": "low",
                "stage": "Implementation"
            },
            {
                "title": "Investigate test failure",
                "status": "blocked",
                "priority": "high",
                "stage": "Testing"
            },
            {
                "title": "Write documentation",
                "status": "done",
                "priority": "medium",
                "stage": "Planning"
            }
        ]

        for task in task_data:
            database.create_task(project_id, **task)

        # Create a matching task in another project.
        database.create_task(
            other_project_id,
            "Other project authentication bug",
            status="blocked",
            priority="high",
            stage="Implementation"
        )

        all_titles = {
            task["title"] for task in task_data
        }

        url = f"/projects/{project_id}/execution"

        # 2. Define valid filtering scenarios.
        valid_cases = [
            (
                "No filters",
                {},
                all_titles
            ),
            (
                "Priority filter",
                {"priority": "high"},
                {
                    "Fix authentication bug",
                    "Build dashboard",
                    "Investigate test failure"
                }
            ),
            (
                "Status filter",
                {"status": "blocked"},
                {
                    "Fix authentication bug",
                    "Fix button alignment",
                    "Investigate test failure"
                }
            ),
            (
                "Stage filter",
                {"stage": "Implementation"},
                {
                    "Fix authentication bug",
                    "Build dashboard",
                    "Fix button alignment"
                }
            ),
            (
                "Combined filters",
                {
                    "status": "blocked",
                    "priority": "high",
                    "stage": "Implementation"
                },
                {"Fix authentication bug"}
            ),
            (
                "No matching tasks",
                {
                    "status": "done",
                    "priority": "high"
                },
                set()
            ),
            (
                "Unknown stage",
                {"stage": "Unknown"},
                set()
            ),
            (
                "Empty filters",
                {
                    "status": "",
                    "priority": "",
                    "stage": ""
                },
                all_titles
            ),
            (
                "Whitespace stage",
                {"stage": "   "},
                all_titles
            )
        ]

        # 3. Test all valid filtering scenarios.
        for name, filters, expected_titles in valid_cases:

            with self.subTest(case=name):

                response = self.client.get(
                    url,
                    query_string=filters
                )

                self.assertEqual(response.status_code, 200)

                html = response.get_data(as_text=True)
                normalized_html = " ".join(html.split())

                # Verify matching tasks are visible.
                for title in expected_titles:
                    self.assertIn(title, html)

                # Verify nonmatching tasks are excluded.
                for title in all_titles - expected_titles:
                    self.assertNotIn(title, html)

                # Verify cross-project isolation.
                self.assertNotIn(
                    "Other project authentication bug",
                    html
                )

                # Verify progress remains unfiltered.
                self.assertIn(
                    "1 of 5 tasks completed",
                    normalized_html
                )

                self.assertIn(
                    'aria-valuenow="20"',
                    html
                )

        # 4. Define invalid filtering scenarios.
        invalid_cases = [
            {"status": "cancelled"},
            {"priority": "urgent"},
            {"status": "invalid", "priority": "high"},
            {"status": "done", "priority": "invalid"}
        ]

        # 5. Verify invalid filters are rejected.
        for filters in invalid_cases:

            with self.subTest(invalid_filters=filters):

                response = self.client.get(
                    url,
                    query_string=filters
                )

                self.assertEqual(response.status_code, 400)

        # 6. Verify isolation in the opposite direction.
        with self.subTest(case="Other project isolation"):

            response = self.client.get(
                f"/projects/{other_project_id}/execution",
                query_string={
                    "status": "blocked",
                    "priority": "high",
                    "stage": "Implementation"
                }
            )

            self.assertEqual(response.status_code, 200)

            html = response.get_data(as_text=True)

            self.assertIn(
                "Other project authentication bug",
                html
            )

            for title in all_titles:
                self.assertNotIn(title, html)



    def test_execution_filter_selection_persistence(self):
        project_id = self.create_test_project()
        url = f"/projects/{project_id}/execution"

        test_cases = [
            (
                "Status selection",
                {"status": "blocked"},
                ["blocked", "", ""]
            ),
            (
                "Priority selection",
                {"priority": "high"},
                ["", "high", ""]
            ),
            (
                "Stage selection",
                {"stage": "Implementation"},
                ["", "", "Implementation"]
            ),
            (
                "Combined selections",
                {
                    "status": "blocked",
                    "priority": "high",
                    "stage": "Implementation"
                },
                ["blocked", "high", "Implementation"]
            ),
            (
                "Clear filters",
                {},
                ["", "", ""]
            )
        ]

        filter_ids = [
            "filter-status",
            "filter-priority",
            "filter-stage"
        ]

        for name, filters, expected_values in test_cases:

            with self.subTest(case=name):

                response = self.client.get(
                    url,
                    query_string=filters
                )

                self.assertEqual(response.status_code, 200)

                html = response.get_data(as_text=True)
                normalized_html = " ".join(html.split())

                for filter_id, expected_value in zip(
                    filter_ids,
                    expected_values
                ):
                    # Locate the specific dropdown.
                    start = normalized_html.index(
                        f'id="{filter_id}"'
                    )

                    end = normalized_html.index(
                        "</select>",
                        start
                    )

                    dropdown = normalized_html[start:end]

                    # Verify the expected option is selected.
                    self.assertIn(
                        f'value="{expected_value}" selected',
                        dropdown
                    )

                    # Verify only one option is selected.
                    self.assertEqual(
                        dropdown.count(" selected"),
                        1
                    )


    def test_execution_task_sorting(self):
        project_id = self.create_test_project()
        other_project_id = self.create_test_project()

        # 1. Create controlled test fixtures.
        task_data = [
            ("Zebra task", "low", "done", "Testing"),
            ("alpha task", "high", "todo", "Implementation"),
            ("Charlie task", "medium", "blocked", "Implementation"),
            ("Bravo task", "high", "in_progress", "Implementation")
        ]

        task_ids = []

        for title, priority, status, stage in task_data:
            task_id = database.create_task(
                project_id,
                title,
                priority=priority,
                status=status,
                stage=stage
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

        # 3. Create a task belonging to another project.
        database.create_task(
            other_project_id,
            "External project task",
            priority="high",
            status="blocked",
            stage="Implementation"
        )

        all_titles = {
            task[0] for task in task_data
        }

        url = f"/projects/{project_id}/execution"

        # 4. Define valid sorting scenarios.
        test_cases = [
            (
                "Default sorting",
                {},
                ["alpha task", "Bravo task",
                "Zebra task", "Charlie task"]
            ),
            (
                "Position sorting",
                {"sort": "position"},
                ["alpha task", "Bravo task",
                "Zebra task", "Charlie task"]
            ),
            (
                "Priority sorting",
                {"sort": "priority"},
                ["alpha task", "Bravo task",
                "Charlie task", "Zebra task"]
            ),
            (
                "Newest first",
                {"sort": "newest"},
                ["Bravo task", "alpha task",
                "Charlie task", "Zebra task"]
            ),
            (
                "Oldest first",
                {"sort": "oldest"},
                ["Zebra task", "Charlie task",
                "alpha task", "Bravo task"]
            ),
            (
                "Status sorting",
                {"sort": "status"},
                ["Charlie task", "Bravo task",
                "alpha task", "Zebra task"]
            ),
            (
                "Alphabetical sorting",
                {"sort": "title"},
                ["alpha task", "Bravo task",
                "Charlie task", "Zebra task"]
            ),
            (
                "Empty sorting parameter",
                {"sort": ""},
                ["alpha task", "Bravo task",
                "Zebra task", "Charlie task"]
            ),
            (
                "Stage filter with status sorting",
                {
                    "stage": "Implementation",
                    "sort": "status"
                },
                ["Charlie task", "Bravo task", "alpha task"]
            ),
            (
                "Priority filter with newest sorting",
                {
                    "priority": "high",
                    "sort": "newest"
                },
                ["Bravo task", "alpha task"]
            ),
            (
                "Combined filters with sorting",
                {
                    "priority": "high",
                    "stage": "Implementation",
                    "sort": "title"
                },
                ["alpha task", "Bravo task"]
            ),
            (
                "No matching tasks",
                {
                    "status": "done",
                    "priority": "high",
                    "sort": "priority"
                },
                []
            )
        ]

        # 5. Verify valid scenarios.
        for name, parameters, expected_titles in test_cases:

            with self.subTest(case=name):

                response = self.client.get(
                    url,
                    query_string=parameters
                )

                self.assertEqual(response.status_code, 200)

                html = response.get_data(as_text=True)
                normalized_html = " ".join(html.split())

                # Verify expected tasks appear.
                for title in expected_titles:
                    self.assertIn(title, html)

                # Verify excluded tasks do not appear.
                for title in all_titles - set(expected_titles):
                    self.assertNotIn(title, html)

                # Verify task ordering.
                actual_titles = sorted(
                    expected_titles,
                    key=lambda title: html.index(title)
                )

                self.assertEqual(
                    actual_titles,
                    expected_titles
                )

                # Verify project isolation.
                self.assertNotIn(
                    "External project task",
                    html
                )

                # Verify overall task progress is unchanged.
                self.assertIn(
                    "1 of 4 tasks completed",
                    normalized_html
                )

                self.assertIn(
                    'aria-valuenow="25"',
                    html
                )

        # 6. Define invalid sorting scenarios.
        invalid_cases = [
            {"sort": "invalid"},
            {"sort": "123"},
            {"sort": "   "},
            {"sort": "priority; DROP TABLE tasks; --"},
            {"sort": "invalid", "status": "blocked"},
            {"sort": "priority", "status": "invalid"},
            {"sort": "title", "priority": "invalid"}
        ]

        # 7. Verify invalid parameters are rejected.
        for parameters in invalid_cases:

            with self.subTest(invalid_parameters=parameters):

                response = self.client.get(
                    url,
                    query_string=parameters
                )

                self.assertEqual(response.status_code, 400)

        # 8. Verify the other project's tasks remain isolated.
        with self.subTest(case="Reverse project isolation"):

            response = self.client.get(
                f"/projects/{other_project_id}/execution",
                query_string={"sort": "priority"}
            )

            self.assertEqual(response.status_code, 200)

            html = response.get_data(as_text=True)

            self.assertIn("External project task", html)

            for title in all_titles:
                self.assertNotIn(title, html)



    def test_execution_sorting_controls(self):
        project_id = self.create_test_project()
        url = f"/projects/{project_id}/execution"

        # 1. Define supported sorting options.
        sort_options = [
            "position",
            "priority",
            "newest",
            "oldest",
            "status",
            "title"
        ]

        # 2. Define selection persistence scenarios.
        test_cases = [
            (
                "Default sorting",
                {},
                "position"
            ),
            (
                "Empty sorting parameter",
                {"sort": ""},
                "position"
            ),
            (
                "Sorting with active filters",
                {
                    "status": "blocked",
                    "priority": "high",
                    "stage": "Implementation",
                    "sort": "newest"
                },
                "newest"
            )
        ]

        # Add a scenario for every sorting option.
        for sort_option in sort_options:

            test_cases.append(
                (
                    f"Sort by {sort_option}",
                    {"sort": sort_option},
                    sort_option
                )
            )

        # 3. Verify sorting controls and persistence.
        for name, parameters, expected_sort in test_cases:

            with self.subTest(case=name):

                response = self.client.get(
                    url,
                    query_string=parameters
                )

                self.assertEqual(response.status_code, 200)

                html = response.get_data(as_text=True)
                normalized_html = " ".join(html.split())

                # Locate the sorting dropdown.
                self.assertIn(
                    'id="filter-sort"',
                    normalized_html
                )

                start = normalized_html.index(
                    'id="filter-sort"'
                )

                end = normalized_html.index(
                    "</select>",
                    start
                )

                dropdown = normalized_html[start:end]

                # Verify the correct query parameter name.
                self.assertIn(
                    'name="sort"',
                    dropdown
                )

                # Verify every sorting option is available.
                for option in sort_options:

                    self.assertIn(
                        f'value="{option}"',
                        dropdown
                    )

                # Verify the active sorting option.
                self.assertIn(
                    f'value="{expected_sort}" selected',
                    dropdown
                )

                # Verify only one option is selected.
                self.assertEqual(
                    dropdown.count(" selected"),
                    1
                )

                # Verify existing filters remain selected.
                filter_values = {
                    "filter-status": parameters.get("status", ""),
                    "filter-priority": parameters.get("priority", ""),
                    "filter-stage": parameters.get("stage", "")
                }

                for filter_id, expected_value in filter_values.items():

                    filter_start = normalized_html.index(
                        f'id="{filter_id}"'
                    )

                    filter_end = normalized_html.index(
                        "</select>",
                        filter_start
                    )

                    filter_dropdown = normalized_html[
                        filter_start:filter_end
                    ]

                    self.assertIn(
                        f'value="{expected_value}" selected',
                        filter_dropdown
                    )

                    self.assertEqual(
                        filter_dropdown.count(" selected"),
                        1
                    )



if __name__ == "__main__":
    unittest.main()
