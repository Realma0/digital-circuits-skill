#!/usr/bin/env python3
"""Serve the Digital circuit commands as an optional local MCP server."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError


CLI = Path(__file__).with_name('digital_project.py').resolve()


def build_server(root, jar, java, nashorn, timeout, customasm=None):
    mcp = FastMCP('digital-circuits', instructions='Inspect, route, and verify local Digital .dig projects.')
    engine = ['--jar', str(jar), '--java', java]
    if nashorn:
        engine.extend(['--nashorn', str(nashorn)])

    def project_path(value):
        path = (root / value).resolve()
        if not path.is_relative_to(root):
            raise ToolError(f'Path must stay inside the configured project root: {value}')
        return str(path)

    def run(operation, arguments):
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        try:
            result = subprocess.run([sys.executable, str(CLI), operation, *arguments], cwd=root, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                                    env=env, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise ToolError(f'Digital {operation} exceeded {timeout:g} seconds.') from error
        except OSError as error:
            raise ToolError(str(error)) from error
        output = result.stdout.strip()
        diagnostic = result.stderr.strip()
        if result.returncode:
            details = '\n'.join(part for part in (output, diagnostic) if part)
            raise ToolError(f'Digital {operation} failed ({result.returncode}).\n{details}')
        return {'output': output, 'diagnostics': diagnostic}

    @mcp.tool()
    def inspect(circuit: str, output: str) -> dict[str, str]:
        """Read pin coordinates and electrical nets from a .dig file and write a JSON snapshot."""
        return run('inspect', [project_path(circuit), *engine, '--out', project_path(output)])

    @mcp.tool()
    def catalog(part: str | None = None, output: str | None = None) -> dict[str, str]:
        """List native component types or show one type's attributes and default pins."""
        args = [*([part] if part is not None else []), *engine, '--root', str(root)]
        if output is not None:
            args.extend(['--out', project_path(output)])
        return run('catalog', args)

    @mcp.tool()
    def doctor() -> dict[str, str]:
        """Check the configured Java, Digital revision, optional tools and headless catalog."""
        return run('doctor', engine)

    @mcp.tool()
    def build(spec: str, output: str, interface: str | None = None, report: str | None = None,
              require_reachable: bool = False, optimize_layout: bool = False) -> dict[str, str]:
        """Build editable Digital sheets from components or truth/FSM tables and check an independent contract."""
        args = [project_path(spec), '--out', project_path(output), *engine]
        for flag, value in [('--interface', interface), ('--report', report)]:
            if value is not None:
                args.extend([flag, project_path(value)])
        if require_reachable:
            args.append('--require-reachable')
        if optimize_layout:
            args.append('--optimize-layout')
        return run('build', args)

    @mcp.tool()
    def explain(circuit: str, output: str | None = None, stats: bool = False,
                limit: int = 80, report: str | None = None) -> dict[str, str]:
        """Summarize ports and hierarchy, optionally trace upstream from one output label."""
        args = [project_path(circuit), *engine, '--limit', str(limit)]
        if output is not None:
            args.append(f'--output={output}')
        if report is not None:
            args.extend(['--report', project_path(report)])
        if stats:
            args.append('--stats')
        return run('explain', args)

    def stimuli(circuit, report, tests, cycles):
        args = [project_path(circuit), *engine, '--report', project_path(report)]
        for flag, value in [('--tests', tests), ('--cycles', cycles)]:
            if value is not None:
                args.extend([flag, project_path(value)])
        return args

    @mcp.tool()
    def mutation_test(circuit: str, report: str, tests: str | None = None, cycles: str | None = None,
                      limit: int = 12, suggest: bool = False, require_all: bool = False) -> dict[str, str]:
        """Check whether a literal table or cycle assertions detect selected faults on temporary copies."""
        args = [*stimuli(circuit, report, tests, cycles), '--limit', str(limit)]
        if suggest:
            args.append('--suggest')
        if require_all:
            args.append('--require-all')
        return run('mutation-test', args)

    @mcp.tool()
    def timing(circuit: str, report: str, tests: str | None = None, cycles: str | None = None,
               watch: list[str] | None = None, vcd: str | None = None,
               fail_on_glitch: bool = False) -> dict[str, str]:
        """Observe Digital microsteps between explicit drives, check settled outputs and optionally export VCD."""
        args = stimuli(circuit, report, tests, cycles)
        for name in watch or []:
            args.append(f'--watch={name}')
        if vcd is not None:
            args.extend(['--vcd', project_path(vcd)])
        if fail_on_glitch:
            args.append('--fail-on-glitch')
        return run('timing', args)

    @mcp.tool()
    def compare(reference: str, candidate: str, clock: str | None = None, reset: str | None = None,
                depth: int = 1, reset_level: int = 1, replay_out: str | None = None,
                report: str | None = None, structure_only: bool = False) -> dict[str, str]:
        """Compare native circuits over a bounded domain or list only structural and geometric differences."""
        args = [project_path(reference), project_path(candidate), '--depth', str(depth), '--reset-level', str(reset_level)]
        for flag, value in [('--clock', clock), ('--reset', reset)]:
            if value is not None:
                args.extend([flag, value])
        if replay_out is not None:
            args.extend(['--replay-out', project_path(replay_out)])
        if report is not None:
            args.extend(['--report', project_path(report)])
        if structure_only:
            args.append('--structure-only')
        return run('compare', [*args, *engine])

    @mcp.tool()
    def verify_suite(suite: str, cache: str | None = None, full: bool = False, report: str | None = None,
                     test_source: str | None = None, require_all_outputs: bool = False) -> dict[str, str]:
        """Run per-sheet vectors or cycles, optionally reusing verified dependency closures."""
        args = [project_path(suite), '--java', java, '--jar', str(jar)]
        if cache is not None:
            args.extend(['--cache', project_path(cache)])
        if full:
            args.append('--full')
        if report is not None:
            args.extend(['--report', project_path(report)])
        if test_source is not None:
            args.append(f'--test-source={test_source}')
        if require_all_outputs:
            args.append('--require-all-outputs')
        return run('verify-suite', args)

    @mcp.tool()
    def preflight(circuit: str) -> dict[str, str]:
        """Build the native simulation model and check definite driver conflicts."""
        return run('preflight', [project_path(circuit), *engine])

    @mcp.tool()
    def package(circuit: str, output: str, include: list[str] | None = None,
                startup_test: str | None = None, preflight_sheets: bool = False,
                suite: str | None = None, suite_report: str | None = None) -> dict[str, str]:
        """Archive resolved files and optionally check each extracted sheet or run a packaged firmware scenario."""
        args = [project_path(circuit), *engine, '--out', project_path(output)]
        if startup_test is not None:
            args.extend(['--startup-test', project_path(startup_test)])
        if preflight_sheets:
            args.append('--preflight-sheets')
        for flag, value in [('--suite', suite), ('--suite-report', suite_report)]:
            if value is not None:
                args.extend([flag, project_path(value)])
        for path in include or []:
            args.extend(['--include', path])
        return run('package', args)

    @mcp.tool()
    def read_spec(spec: str, output: str | None = None, ocr: str | None = None, ocr_lang: str = 'eng',
                  requirements_out: str | None = None) -> dict[str, str]:
        """Extract text and optional review candidates. PDF OCR modes include missing, sparse and all."""
        args = [project_path(spec)]
        if ocr is not None:
            args.extend(['--ocr', ocr, '--ocr-lang', ocr_lang])
        if output is not None:
            args.extend(['--out', project_path(output)])
        if requirements_out is not None:
            args.extend(['--requirements-out', project_path(requirements_out)])
        return run('read-spec', args)

    @mcp.tool()
    def check_interface(circuit: str, interface: str | None = None, tests: str | None = None) -> dict[str, str]:
        """Compare declared Digital ports against expected JSON ports or literal test columns."""
        args = [project_path(circuit)]
        for flag, path in [('--interface', interface), ('--tests', tests)]:
            if path is not None:
                args.extend([flag, project_path(path)])
        return run('check-interface', args)

    @mcp.tool()
    def template_check(original: str, candidate: str, allow_attributes: list[str] | None = None,
                       protect_startup: str | None = None, fill_fields: list[str] | None = None) -> dict[str, str]:
        """Protect components and nets. Set protect_startup to 'settings' or 'firmware' for boot checks."""
        args = [project_path(original), project_path(candidate), *engine]
        if protect_startup is not None:
            args.extend(['--protect-startup', protect_startup])
        for attribute in allow_attributes or []:
            args.append(f'--allow-attribute={attribute}')
        for field in fill_fields or []:
            args.append(f'--fill-field={field}')
        return run('template-check', args)

    @mcp.tool()
    def check_submission(archive: str, contract: str) -> dict[str, str]:
        """Validate a ZIP filename and exact required or optional contents."""
        return run('check-submission', [project_path(archive), '--contract', project_path(contract)])

    if customasm:
        @mcp.tool()
        def assemble(sources: list[str], output: str, word_bits: int = 16,
                     expected_hex: str | None = None, legacy: bool = False) -> dict[str, str]:
            """Assemble trusted project sources using the host-configured customasm executable."""
            args = [*(project_path(source) for source in sources), '--out', project_path(output),
                    '--customasm', customasm, '--word-bits', str(word_bits)]
            if expected_hex is not None:
                args.extend(['--expect-hex', project_path(expected_hex)])
            if legacy:
                args.append('--legacy')
            return run('assemble', args)

    @mcp.tool()
    def route(layout: str, plan: str, output: str, pins: str | None = None, grid: int = 20,
              circuit_key: str | None = None, priority: list[str] | None = None,
              guides: str | None = None, report: str | None = None, nets: list[str] | None = None,
              replace_nets: list[str] | None = None) -> dict[str, str]:
        """Route a placed layout or edit selected nets using native before-and-after verification."""
        args = [project_path(layout), '--plan', project_path(plan),
                '--out', project_path(output), '--grid', str(grid)]
        if circuit_key is not None:
            args.extend(['--circuit-key', circuit_key])
        for net in priority or []:
            args.extend(['--priority', net])
        for flag, path in [('--pins', pins), ('--guides', guides), ('--report', report)]:
            if path is not None:
                args.extend([flag, project_path(path)])
        if nets or replace_nets:
            args.extend(engine)
        for flag, names in [('--net', nets), ('--replace-net', replace_nets)]:
            for name in names or []:
                args.append(f'{flag}={name}')
        return run('route', args)

    @mcp.tool()
    def verify(circuit: str, plan: str | None = None, tests: str | None = None, svg: str | None = None,
               expect_tests: int | None = None, no_tunnels: bool = False,
               local_project: bool = False, strict: bool = False,
               cycles: str | None = None, baseline: str | None = None,
               peripherals: str | None = None, preflight: bool = False,
               trace_out: str | None = None, assembly: str | None = None,
               reference: str | None = None, replay_out: str | None = None,
               svg_report: str | None = None, interface: str | None = None, behavior: str | None = None,
               report: str | None = None, test_source: str = 'auto', require_output: list[str] | None = None,
               require_all_outputs: bool = False, require_complete: bool = False,
               require_reachable: bool = False, diagnose: bool = False) -> dict[str, str]:
        """Run tests, processor or peripheral scenarios, and optional project structure checks."""
        args = [project_path(circuit), *engine]
        for flag, path in [('--plan', plan), ('--tests', tests), ('--svg', svg), ('--cycles', cycles),
                           ('--baseline', baseline), ('--peripherals', peripherals), ('--trace-out', trace_out),
                           ('--assembly', assembly), ('--reference', reference), ('--replay-out', replay_out),
                           ('--svg-report', svg_report), ('--interface', interface), ('--behavior', behavior),
                           ('--report', report)]:
            if path is not None:
                args.extend([flag, project_path(path)])
        if assembly is not None:
            if not customasm:
                raise ToolError('Start the MCP server with --customasm to allow trusted assembly sources.')
            args.extend(['--customasm', customasm])
        if expect_tests is not None:
            args.extend(['--expect-tests', str(expect_tests)])
        if no_tunnels:
            args.append('--no-tunnels')
        if local_project:
            args.append('--local-project')
        if strict:
            args.append('--strict')
        if preflight:
            args.append('--preflight')
        args.append(f'--test-source={test_source}')
        for name in require_output or []:
            args.append(f'--require-output={name}')
        for flag, value in [('--require-all-outputs', require_all_outputs), ('--require-complete', require_complete),
                            ('--require-reachable', require_reachable), ('--diagnose', diagnose)]:
            if value:
                args.append(flag)
        return run('verify', args)

    return mcp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path, help='Project directory for tool path arguments')
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default=os.environ.get('DIGITAL_JAVA', 'java'))
    parser.add_argument('--nashorn', type=Path, help='Optional Java 8 Nashorn JAR')
    parser.add_argument('--call-timeout', type=float, default=180)
    parser.add_argument('--customasm', help='Enable assembly of trusted sources and their includes using this executable')
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    jar = args.jar.expanduser().resolve()
    if not root.is_dir() or not jar.is_file() or args.call_timeout <= 0:
        parser.error('Use an existing --root directory and --jar file and a positive --call-timeout.')
    java = str(Path(args.java).expanduser().resolve()) if Path(args.java).parent != Path('.') or args.java.startswith('.') else args.java
    nashorn = args.nashorn.expanduser().resolve() if args.nashorn else None
    customasm = args.customasm
    if customasm and (Path(customasm).parent != Path('.') or customasm.startswith('.')):
        customasm = str(Path(customasm).expanduser().resolve())
    build_server(root, jar, java, nashorn, args.call_timeout, customasm).run(transport='stdio')


if __name__ == '__main__':
    main()
