from odoo import models, fields, api
import base64
import requests
from requests.auth import HTTPBasicAuth
import re


def sanitize_name(name):
    """Sanitize folder/file names for Nextcloud (preserve readability)."""
    if not name:
        return "Unknown"
    name = name.strip()
    # Replace only problematic chars, keep spaces and capital letters
    name = re.sub(r"[\\/]", "_", name)  # replace slashes with underscore
    return name


class ProjectTask(models.Model):
    _inherit = "project.task"

    def action_sync_to_nextcloud(self):
        """Sync all related categorized attachments of this task to Nextcloud"""
        messages = []
        for task in self:
            try:
                # 🔹 Installation Report
                for attachment in task.installation_report:
                    attachment._upload_to_nextcloud(task, "Installation Report")

                # 🔹 Signed DC
                for attachment in task.signed_dc:
                    attachment._upload_to_nextcloud(task, "Signed DC")

                # 🔹 Others
                for attachment in task.others:
                    attachment._upload_to_nextcloud(task, "Others")

                messages.append(f"✅ Task {task.name}: Files uploaded successfully!")

            except Exception as e:
                messages.append(f"❌ Task {task.name}: Error uploading - {str(e)}")

        # 🔔 Notify user
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Cloud Sync",
                "message": "\n".join(messages),
                "sticky": True,   # stays until dismissed
                "type": "success" if all("✅" in msg for msg in messages) else "danger",
            },
        }


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    def _ensure_folder(self, url, auth):
        """Ensure full folder path exists in Nextcloud (recursively)."""
        parts = url.rstrip("/").split("/")
        base = "/".join(parts[:5])  # http://host/remote.php/dav/files/{username}
        path_parts = parts[5:]

        current = base
        for part in path_parts:
            current = f"{current}/{part}"
            check = requests.request("PROPFIND", current, auth=auth)
            if check.status_code == 404:
                res = requests.request("MKCOL", current, auth=auth)
                if res.status_code not in (201, 200, 204):
                    raise ValueError(f"Failed to create folder {current}: {res.status_code} - {res.text}")

    def _upload_to_nextcloud(self, task, category):
        """Upload a single attachment to Nextcloud in the right category folder."""
        username = self.env['ir.config_parameter'].sudo().get_param("nextcloud.username")
        password = self.env['ir.config_parameter'].sudo().get_param("nextcloud.password")

        if not username or not password:
            raise ValueError("Nextcloud credentials not set in System Parameters!")

        auth = HTTPBasicAuth(username, password)

        # 🔹 Base path
        base_url = f"http://10.10.192.31/remote.php/dav/files/{username}/Reports"

        # 🔹 Folder structure: District / Sale Order / Category
        district_name = sanitize_name(task.district_id.name if task.district_id else "Unknown")
        so_name = sanitize_name(task.sale_order_id.name if task.sale_order_id else "NoSO")
        category_name = sanitize_name(category)  # keep title case (Installation Report, etc.)

        task_folder = f"{base_url}/{so_name}/{district_name}/{category_name}"

        # Ensure path exists
        self._ensure_folder(task_folder, auth)

        # Upload file
        file_content = base64.b64decode(self.datas or b'')
        file_name = sanitize_name(self.name)
        file_url = f"{task_folder}/{file_name}"
        response = requests.put(file_url, auth=auth, data=file_content)

        if response.status_code not in (200, 201, 204):
            raise ValueError(
                f"Nextcloud sync failed for {self.name}: {response.status_code} - {response.text}"
            )
