import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transfer


class ParseVolumeSpecTests(unittest.TestCase):
    def test_service_volume_defaults_path_to_dot(self) -> None:
        self.assertEqual(
            transfer.parse_volume_spec("python:root"),
            ("python", "root", "."),
        )

    def test_relative_path(self) -> None:
        self.assertEqual(
            transfer.parse_volume_spec("python:root:src"),
            ("python", "root", "src"),
        )

    def test_path_may_contain_colons(self) -> None:
        self.assertEqual(
            transfer.parse_volume_spec("python:root:foo:bar"),
            ("python", "root", "foo:bar"),
        )

    def test_empty_path_becomes_dot(self) -> None:
        self.assertEqual(
            transfer.parse_volume_spec("python:root:"),
            ("python", "root", "."),
        )

    def test_missing_volume_raises(self) -> None:
        with self.assertRaises(ValueError):
            transfer.parse_volume_spec("python:")

    def test_no_colon_raises(self) -> None:
        with self.assertRaises(ValueError):
            transfer.parse_volume_spec("python")


class ClassifyAndDirectionTests(unittest.TestCase):
    def test_import_when_host_then_spec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            direction, host, spec = transfer.detect_direction(
                "../app",
                "python:root:src",
                {"python"},
                cwd,
            )
            self.assertEqual(direction, "import")
            self.assertEqual(host, "../app")
            self.assertEqual(spec, "python:root:src")

    def test_export_when_spec_then_host(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            direction, host, spec = transfer.detect_direction(
                "python:root:src",
                "../app",
                {"python"},
                cwd,
            )
            self.assertEqual(direction, "export")
            self.assertEqual(host, "../app")
            self.assertEqual(spec, "python:root:src")

    def test_host_path_with_colon_is_host_if_service_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            kind = transfer.classify_arg("weird:name", {"python"}, cwd)
            self.assertEqual(kind, "host")

    def test_both_specs_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            with self.assertRaises(ValueError) as ctx:
                transfer.detect_direction(
                    "python:root:a",
                    "python:cache:b",
                    {"python"},
                    cwd,
                )
            self.assertIn("both arguments", str(ctx.exception))

    def test_neither_spec_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            with self.assertRaises(ValueError) as ctx:
                transfer.detect_direction("./a", "./b", {"python"}, cwd)
            self.assertIn("neither argument", str(ctx.exception))

    def test_ambiguous_when_spec_shaped_local_directory_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "python:root:src").mkdir()
            with self.assertRaises(ValueError) as ctx:
                transfer.detect_direction(
                    "python:root:src",
                    "./out",
                    {"python"},
                    cwd,
                )
            self.assertIn("ambiguous", str(ctx.exception))


class ResolveVolumeKeyTests(unittest.TestCase):
    def test_exact_compose_key(self) -> None:
        mounts = {"root": "/home/user/proj", "cache": "/home/user/.cache/pip"}
        self.assertEqual(transfer.resolve_volume_key("cache", "python", mounts), "cache")

    def test_container_specific_short_name(self) -> None:
        mounts = {
            "root": "/home/user/proj",
            "chrome_local": "/home/user/.local",
        }
        self.assertEqual(
            transfer.resolve_volume_key("local", "chrome", mounts),
            "chrome_local",
        )

    def test_unknown_volume_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            transfer.resolve_volume_key("nope", "python", {"root": "/x"})
        self.assertIn("not mounted", str(ctx.exception))


class VolumeRelativePathTests(unittest.TestCase):
    mount = "/home/user/project"

    def test_dot_is_volume_root(self) -> None:
        self.assertEqual(transfer.volume_relative_path(".", self.mount), ".")

    def test_relative_path(self) -> None:
        self.assertEqual(transfer.volume_relative_path("src/app", self.mount), "src/app")

    def test_absolute_under_mount(self) -> None:
        self.assertEqual(
            transfer.volume_relative_path("/home/user/project/src", self.mount),
            "src",
        )

    def test_absolute_equal_to_mount(self) -> None:
        self.assertEqual(
            transfer.volume_relative_path("/home/user/project", self.mount),
            ".",
        )

    def test_absolute_outside_mount_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            transfer.volume_relative_path("/home/user/other", self.mount)
        self.assertIn("not under volume mount", str(ctx.exception))

    def test_parent_escape_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            transfer.volume_relative_path("foo/../../etc", self.mount)
        self.assertIn("escapes", str(ctx.exception))

    def test_normalized_relative_stays_inside(self) -> None:
        self.assertEqual(
            transfer.volume_relative_path("foo/../bar", self.mount),
            "bar",
        )


class PathImpliesDirectoryTests(unittest.TestCase):
    def test_trailing_slash(self) -> None:
        self.assertTrue(transfer.path_implies_directory("some-dir/"))

    def test_nested_trailing_slash(self) -> None:
        self.assertTrue(transfer.path_implies_directory("a/b/"))

    def test_no_trailing_slash(self) -> None:
        self.assertFalse(transfer.path_implies_directory("some-dir"))

    def test_empty(self) -> None:
        self.assertFalse(transfer.path_implies_directory(""))


class ResolveImportFileRelTests(unittest.TestCase):
    def test_volume_root_uses_basename(self) -> None:
        self.assertEqual(
            transfer.resolve_import_file_rel(".", "config.json", dest_is_dir=True),
            "config.json",
        )

    def test_existing_dir_joins_basename(self) -> None:
        self.assertEqual(
            transfer.resolve_import_file_rel("src", "config.json", dest_is_dir=True),
            "src/config.json",
        )

    def test_trailing_slash_dir_joins_basename(self) -> None:
        self.assertEqual(
            transfer.resolve_import_file_rel("some-dir", "file.ext", dest_is_dir=True),
            "some-dir/file.ext",
        )

    def test_file_path_kept_when_not_dir(self) -> None:
        self.assertEqual(
            transfer.resolve_import_file_rel(
                "config.json", "other.json", dest_is_dir=False
            ),
            "config.json",
        )

    def test_nested_file_path_kept(self) -> None:
        self.assertEqual(
            transfer.resolve_import_file_rel(
                "cfg/app.json", "local.json", dest_is_dir=False
            ),
            "cfg/app.json",
        )


class ResolveImportDirRelTests(unittest.TestCase):
    def test_contents_become_dest_without_slash(self) -> None:
        self.assertEqual(
            transfer.resolve_import_dir_rel(
                "dest", "dir", dest_is_dir=False, source_has_slash=False
            ),
            "dest",
        )

    def test_trailing_slash_nests_basename(self) -> None:
        self.assertEqual(
            transfer.resolve_import_dir_rel(
                "dest", "dir", dest_is_dir=True, source_has_slash=False
            ),
            "dest/dir",
        )

    def test_volume_root_without_slash(self) -> None:
        self.assertEqual(
            transfer.resolve_import_dir_rel(
                ".", "dir", dest_is_dir=False, source_has_slash=False
            ),
            ".",
        )


class ResolveExportDirHostTests(unittest.TestCase):
    def test_contents_become_dest_without_slash(self) -> None:
        dest = Path("/tmp/out")
        self.assertEqual(
            transfer.resolve_export_dir_host(
                dest, "a/solidify", dest_is_dir=False, source_has_slash=False
            ),
            dest,
        )

    def test_trailing_slash_nests_basename(self) -> None:
        dest = Path("/tmp/out")
        self.assertEqual(
            transfer.resolve_export_dir_host(
                dest, "a/solidify", dest_is_dir=True, source_has_slash=False
            ),
            dest / "solidify",
        )

    def test_volume_root_has_no_basename(self) -> None:
        dest = Path("/tmp/out")
        self.assertEqual(
            transfer.resolve_export_dir_host(
                dest, ".", dest_is_dir=True, source_has_slash=False
            ),
            dest,
        )


class DirectoryTransferSlashTests(unittest.TestCase):
    def test_import_resolves_and_confirms_actual_target(self) -> None:
        for source_slash in (False, True):
            for dest_slash in (False, True):
                with self.subTest(source_slash=source_slash, dest_slash=dest_slash):
                    with tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        source = root / "to-do-project"
                        source.mkdir()
                        service = root / "services" / "default"
                        service.mkdir(parents=True)
                        (service / "docker-compose.yaml").write_text(
                            "services:\n  default:\n    volumes:\n"
                            "      - root:/home/user\n"
                        )
                        (root / ".env").write_text("CONTAINER_USER_ID=1000\n")
                        host_arg = str(source) + ("/" if source_slash else "")
                        spec = "default:root:/home/user/to-do" + (
                            "/" if dest_slash else ""
                        )
                        expected = (
                            "to-do/to-do-project"
                            if dest_slash and not source_slash
                            else "to-do"
                        )
                        with (
                            patch.object(transfer, "WORK_DIR", root),
                            patch.object(transfer, "SERVICES_DIR", root / "services"),
                            patch.object(transfer, "ENV_FILE", root / ".env"),
                            patch.object(transfer, "COMPOSE_FILE", root / "docker-compose.yaml"),
                            patch.object(transfer, "require_docker"),
                            patch.object(transfer, "running_services", return_value=set()),
                            patch.object(transfer, "docker_volume_exists", return_value=True),
                            patch.object(transfer, "volume_path_is_file", return_value=False),
                            patch.object(transfer, "volume_target_exists", return_value=True),
                            patch.object(transfer, "confirm_overwrite") as confirm,
                            patch.object(transfer, "run_transfer") as run,
                            contextlib.redirect_stdout(io.StringIO()),
                        ):
                            transfer.main([host_arg, spec])
                        confirm.assert_called_once_with(
                            f"default:root:{expected}", volume_root=False, force=False
                        )
                        self.assertEqual(run.call_args.kwargs["rel"], expected)
                        self.assertEqual(run.call_args.kwargs["host_mount"], source)
                        self.assertTrue(run.call_args.kwargs["overwrite"])

    def test_export_resolves_and_confirms_actual_target(self) -> None:
        for source_slash in (False, True):
            for dest_slash in (False, True):
                with self.subTest(source_slash=source_slash, dest_slash=dest_slash):
                    with tempfile.TemporaryDirectory() as tmp:
                        root = Path(tmp)
                        service = root / "services" / "default"
                        service.mkdir(parents=True)
                        (service / "docker-compose.yaml").write_text(
                            "services:\n  default:\n    volumes:\n"
                            "      - root:/home/user\n"
                        )
                        (root / ".env").write_text("CONTAINER_USER_ID=1000\n")
                        dest = root / "dest"
                        (dest / "source").mkdir(parents=True)
                        spec = "default:root:source" + ("/" if source_slash else "")
                        host_arg = str(dest) + ("/" if dest_slash else "")
                        expected = dest / "source" if dest_slash and not source_slash else dest
                        with (
                            patch.object(transfer, "WORK_DIR", root),
                            patch.object(transfer, "SERVICES_DIR", root / "services"),
                            patch.object(transfer, "ENV_FILE", root / ".env"),
                            patch.object(transfer, "COMPOSE_FILE", root / "docker-compose.yaml"),
                            patch.object(transfer, "require_docker"),
                            patch.object(transfer, "running_services", return_value=set()),
                            patch.object(transfer, "docker_volume_exists", return_value=True),
                            patch.object(transfer, "volume_path_is_file", return_value=False),
                            patch.object(transfer, "volume_path_is_dir", return_value=True),
                            patch.object(transfer, "confirm_overwrite") as confirm,
                            patch.object(transfer, "run_transfer") as run,
                            contextlib.redirect_stdout(io.StringIO()),
                        ):
                            transfer.main([spec, host_arg])
                        confirm.assert_called_once_with(
                            str(expected), volume_root=False, force=False
                        )
                        self.assertEqual(run.call_args.kwargs["rel"], "source")
                        self.assertEqual(run.call_args.kwargs["host_mount"], expected)
                        self.assertTrue(run.call_args.kwargs["overwrite"])


class ResolveExportFileHostTests(unittest.TestCase):
    def test_into_existing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            host = Path(tmp)
            self.assertEqual(
                transfer.resolve_export_file_host(host, "config.json"),
                host / "config.json",
            )

    def test_exact_file_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.json"
            self.assertEqual(
                transfer.resolve_export_file_host(dest, "config.json"),
                dest,
            )

    def test_nested_rename_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "outdir" / "file.json"
            self.assertEqual(
                transfer.resolve_export_file_host(dest, "config.json"),
                dest,
            )

    def test_trailing_slash_forces_into_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "outdir"
            self.assertEqual(
                transfer.resolve_export_file_host(
                    dest, "config.json", dest_is_dir=True
                ),
                dest / "config.json",
            )


class EnsureParentDirTests(unittest.TestCase):
    def test_creates_missing_parents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "outdir" / "file.json"
            transfer.ensure_parent_dir(dest)
            self.assertTrue(dest.parent.is_dir())

    def test_parent_file_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "outdir"
            parent.write_text("not a dir")
            dest = parent / "file.json"
            with self.assertRaises(ValueError) as ctx:
                transfer.ensure_parent_dir(dest)
            self.assertIn("not a directory", str(ctx.exception))


class ServiceVolumeMountsTests(unittest.TestCase):
    def test_parses_service_list_not_top_level_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "docker-compose.yaml"
            path.write_text(
                "services:\n"
                "    python:\n"
                "        volumes:\n"
                "            - root:/home/${CONTAINER_USER}/${PROJECT}\n"
                "            - cache:/home/${CONTAINER_USER}/.cache/pip\n"
                "        build:\n"
                "            context: .\n"
                "\n"
                "volumes:\n"
                "    root:\n"
                "    cache:\n"
            )
            mounts = transfer.service_volume_mounts(path)
            self.assertEqual(
                mounts,
                {
                    "root": "/home/${CONTAINER_USER}/${PROJECT}",
                    "cache": "/home/${CONTAINER_USER}/.cache/pip",
                },
            )


class InterpolateMountTests(unittest.TestCase):
    def test_substitutes_env(self) -> None:
        self.assertEqual(
            transfer.interpolate_mount(
                "/home/${CONTAINER_USER}/${PROJECT}",
                {"CONTAINER_USER": "me", "PROJECT": "app"},
            ),
            "/home/me/app",
        )
