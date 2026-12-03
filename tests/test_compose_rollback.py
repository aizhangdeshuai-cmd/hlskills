"""Exercise the documented rollback with real Compose config and simulated containers."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest


GUIDE = Path(__file__).resolve().parents[1] / "hldeploy/SKILL.md"
DIGEST = "registry.invalid/orders@sha256:" + "a" * 64


class ComposeRollback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("docker") or subprocess.run(
            ["docker", "compose", "version"], capture_output=True
        ).returncode:
            raise unittest.SkipTest("需要 Docker Compose CLI")
        examples = re.findall(r"```bash\n(.*?)\n```", GUIDE.read_text(), re.S)
        cls.example, = [code for code in examples if "docker compose up" in code]

    def rehearse(self, configured_image, last_container="running fixture-image"):
        # Only the read-only config command reaches Docker. Exercise both replica checks.
        docker = """
docker() {
  case "$1 $2" in
    "compose config") command docker "$@" ;;
    "compose up") [[ "${@: -1}" == "api" ]] || return 1; echo updating-api ;;
    "compose ps") printf 'container-A\ncontainer-B\n' ;;
    "image inspect") [[ "${@: -1}" == "$PREVIOUS_IMAGE" ]] && echo fixture-image ;;
    "inspect --format")
      if [[ "${@: -1}" == "container-B" ]]; then echo "$LAST_CONTAINER"; else echo 'running fixture-image'; fi ;;
    *) return 2 ;;
  esac
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "compose.yaml"
            project.write_text("services:\n  api:\n    image: " + configured_image + "\n")
            env = dict(os.environ, COMPOSE_FILE=str(project), COMPOSE_PROJECT_NAME="rollback-test",
                       SERVICE="api", PREVIOUS_IMAGE=DIGEST, LAST_CONTAINER=last_container)
            return subprocess.run(["bash", "-c", docker + self.example], cwd=tmp, env=env,
                                  capture_output=True, text=True)

    def test_uses_service_and_checks_running_replicas(self):
        result = self.rehearse("${API_IMAGE}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("updating-api", result.stdout)
        self.assertIn("container-B running fixture-image", result.stdout)

    def test_wrong_config_stops_before_update(self):
        result = self.rehearse("registry.invalid/orders:current")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("服务配置仍指向", result.stderr)
        self.assertNotIn("updating-api", result.stdout)

    def test_wrong_running_image_fails_verification(self):
        result = self.rehearse("${API_IMAGE}", "running other-image")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("容器状态或镜像 ID 不符", result.stderr)


if __name__ == "__main__":
    unittest.main()
