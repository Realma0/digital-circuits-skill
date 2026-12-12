"""Run a four-row Digital circuit through pin inspection, routing, and simulation."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


SCRIPTS = Path(__file__).resolve().parents[1] / 'digital-circuits' / 'scripts'
LAYOUT = '''<?xml version="1.0" encoding="utf-8"?>
<circuit>
  <version>1</version>
  <attributes/>
  <visualElements>
    <visualElement>
      <elementName>In</elementName>
      <elementAttributes><entry><string>Label</string><string>A</string></entry></elementAttributes>
      <pos x="80" y="100"/>
    </visualElement>
    <visualElement>
      <elementName>In</elementName>
      <elementAttributes><entry><string>Label</string><string>B</string></entry></elementAttributes>
      <pos x="80" y="140"/>
    </visualElement>
    <visualElement>
      <elementName>And</elementName>
      <elementAttributes/>
      <pos x="180" y="100"/>
    </visualElement>
    <visualElement>
      <elementName>Out</elementName>
      <elementAttributes><entry><string>Label</string><string>Y</string></entry></elementAttributes>
      <pos x="320" y="120"/>
    </visualElement>
    <visualElement>
      <elementName>Testcase</elementName>
      <elementAttributes>
        <entry><string>Label</string><string>AND truth table</string></entry>
        <entry>
          <string>Testdata</string>
          <testData><dataString>A B Y
0 0 0
0 1 0
1 0 0
1 1 1
</dataString></testData>
        </entry>
      </elementAttributes>
      <pos x="180" y="220"/>
    </visualElement>
  </visualElements>
  <wires/>
</circuit>
'''


def write_fixture(folder):
    folder.mkdir()
    (folder/'layout.dig').write_text(LAYOUT, encoding='utf-8')
    terminals = [(0, 'out', 'A'), (1, 'out', 'B'), (2, 'In_1', 'A'),
                 (2, 'In_2', 'B'), (2, 'out', 'Y'), (3, 'in', 'Y')]
    plan = {'and_gate.dig': [{'element': i, 'pin': pin, 'net': net} for i, pin, net in terminals]}
    (folder/'plan.json').write_text(json.dumps(plan), encoding='utf-8')
    (folder/'guides.json').write_text(json.dumps({'zones': {'inputs': [0, 1], 'logic': [2], 'output': [3]}}))
    (folder/'cycles.json').write_text(json.dumps({'clock': 'A', 'inputs': ['B'], 'outputs': ['Y'],
        'cycles': [{'drive': {'B': 1}, 'before': {'Y': 0}, 'rising': {'Y': 1}, 'falling': {'Y': 0}}]}))


def check_outputs(folder):
    snapshot = json.loads((folder/'pins.json').read_text(encoding='utf-8'))
    assert [part['kind'] for part in snapshot['elements']] == ['In', 'In', 'And', 'Out', 'Testcase']
    assert all(pin['net'] is None for part in snapshot['elements'] for pin in part['pins'])
    schematic = ET.parse(folder/'and_gate.dig')
    assert len(schematic.findall('./wires/wire')) == 3
    assert ET.parse(folder/'and_gate.svg').getroot().tag == '{http://www.w3.org/2000/svg}svg'


def cli_smoke(folder, java, jar):
    cli = [sys.executable, str(SCRIPTS/'digital_project.py')]
    engine = ['--jar', str(jar), '--java', java]
    subprocess.run([*cli, 'inspect', 'layout.dig', *engine, '--out', 'pins.json'], cwd=folder, check=True)
    subprocess.run([*cli, 'route', 'layout.dig', '--pins', 'pins.json', '--plan', 'plan.json',
                    '--out', 'and_gate.dig'], cwd=folder, check=True)
    subprocess.run([*cli, 'verify', 'and_gate.dig', *engine, '--plan', 'plan.json', '--no-tunnels',
                    '--expect-tests', '1', '--svg', 'and_gate.svg'], cwd=folder, check=True)
    check_outputs(folder)


async def mcp_smoke(folder, java, jar):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = {key: os.environ[key] for key in ('PYTHONPATH', 'PYTHONDONTWRITEBYTECODE', 'DIGITAL_ISOLATED_PREFS')
           if key in os.environ}
    parameters = StdioServerParameters(command=sys.executable, env=env,
        args=[str(SCRIPTS/'mcp_server.py'), '--root', str(folder), '--jar', str(jar), '--java', java,
              '--call-timeout', '45'])
    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            assert {tool.name for tool in (await session.list_tools()).tools} == {
                'read_spec', 'check_interface', 'inspect', 'catalog', 'build', 'preflight', 'package', 'route',
                'verify', 'compare', 'verify_suite', 'template_check', 'check_submission',
                'doctor', 'explain', 'timing', 'mutation_test'}
            (folder/'spec.md').write_text('Compute A AND B.', encoding='utf-8')
            (folder/'vectors.txt').write_text('A B Y\n0 1 0\n1 1 1\n', encoding='utf-8')
            (folder/'contract.json').write_text('{"required":["and_gate.dig","vectors.txt"]}', encoding='utf-8')
            (folder/'reference.json').write_text(json.dumps({
                'model': 'transactions', 'clock': 'A', 'steps': [{'inputs': {'B': 1}, 'ticks': 2}],
                'streams': [{'name': 'sample', 'phase': 'rising', 'when': {'A': 1},
                             'expected': [{'Y': 1}, {'Y': 1}]}]}), encoding='utf-8')
            (folder/'boot.json').write_text('{"cases":[{"name":"Boot","steps":[{"inputs":{"A":1,"B":1},'
                                            '"signals":{"Y":1}}]}]}', encoding='utf-8')
            calls = [
                ('catalog', {'part': 'And', 'output': 'and-component.json'}),
                ('read_spec', {'spec': 'spec.md', 'output': 'extracted.md'}),
                ('check_interface', {'circuit': 'layout.dig', 'tests': 'vectors.txt'}),
                ('inspect', {'circuit': 'layout.dig', 'output': 'pins.json'}),
                ('route', {'layout': 'layout.dig', 'pins': 'pins.json', 'plan': 'plan.json', 'output': 'and_gate.dig',
                           'guides': 'guides.json', 'report': 'routing.json'}),
                ('verify', {'circuit': 'and_gate.dig', 'plan': 'plan.json', 'no_tunnels': True,
                            'expect_tests': 1, 'svg': 'and_gate.svg', 'strict': True, 'cycles': 'cycles.json',
                            'baseline': 'pins.json'}),
                ('verify', {'circuit': 'and_gate.dig', 'tests': 'vectors.txt', 'expect_tests': 1}),
                ('verify', {'circuit': 'and_gate.dig', 'tests': 'vectors.txt', 'expect_tests': 2,
                            'test_source': 'both', 'require_all_outputs': True, 'report': 'evidence.json'}),
                ('verify', {'circuit': 'and_gate.dig', 'reference': 'reference.json', 'replay_out': 'replay.json'}),
                ('verify', {'circuit': 'and_gate.dig', 'peripherals': 'replay.json'}),
                ('preflight', {'circuit': 'and_gate.dig'}),
                ('package', {'circuit': 'and_gate.dig', 'output': 'project.zip', 'include': ['vectors.txt'],
                             'startup_test': 'boot.json', 'preflight_sheets': True}),
                ('template_check', {'original': 'layout.dig', 'candidate': 'and_gate.dig', 'protect_startup': 'settings'}),
                ('check_submission', {'archive': 'project.zip', 'contract': 'contract.json'}),
                ('route', {'layout': 'and_gate.dig', 'plan': 'plan.json', 'output': 'revised.dig',
                           'replace_nets': ['Y']}),
            ]
            for operation, kwargs in calls:
                result = await session.call_tool(operation, kwargs)
                assert not result.isError, result.content
                print(f'MCP {operation}: passed')
            outside = await session.call_tool('inspect', {'circuit': '../outside.dig', 'output': 'outside.json'})
            assert outside.isError and 'project root' in str(outside.content), outside.content
    evidence = json.loads((folder/'evidence.json').read_text(encoding='utf-8'))
    assert evidence['sources']['embedded']['status'] == evidence['sources']['external']['status'] == 'passed'
    assert evidence['coverage']['assertions'] == {'Y': 2}
    assert json.loads((folder/'routing.json').read_text())['nets']['Y']['zones'] == ['logic', 'output']
    assert ET.parse(folder/'revised.dig').find('./wires/wire') is not None
    check_outputs(folder)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', type=Path, required=True)
    parser.add_argument('--java', default='java')
    parser.add_argument('--mcp', action='store_true', help='Also exercise tools over MCP stdio')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='digital-smoke-') as scratch:
        root = Path(scratch).resolve()
        cli = root/'cli'
        write_fixture(cli)
        cli_smoke(cli, args.java, args.jar.resolve())
        if args.mcp:
            mcp = root/'mcp'
            write_fixture(mcp)
            asyncio.run(asyncio.wait_for(mcp_smoke(mcp, args.java, args.jar.resolve()), timeout=120))
