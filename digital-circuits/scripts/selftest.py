#!/usr/bin/env python3
"""Exercise the skill offline, optionally running native projects in a new directory."""
import argparse
from contextlib import redirect_stdout, redirect_stderr
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import io
import os
import json
import sys

import digital_project as dp
from attribute_checks import check_attributes
from behavior import synthesize
from behavior_checks import reachability, expand
from project_baseline import digest
from read_spec import requirement_candidates, equation, M
from reference_model import fifo
from test_tables import SIGNAL
from test_evidence import vector_evidence
from timing_trace import summarize


def check(value, message):
    if not value:
        raise AssertionError(message)


def reject(message, call):
    try:
        call()
    except ValueError as error:
        check(message in str(error), f'Unexpected diagnostic: {error}')
    else:
        raise AssertionError(f'Missing expected error: {message}')


def evaluate(sheet, names, output):
    """Independent evaluator on emitted pins. One Python integer stores the complete truth column."""
    n = len(names)
    mask = (1 << (1 << n))-1
    env = {f'{p}.out': sum(1 << i for i in range(1 << n) if i & (1 << (n-1-k))) for k,p in enumerate(names)}
    drivers = {load: net[0] for net in sheet['nets'].values() for load in net[1:]}

    def read(pin):
        if pin in env:
            return env[pin]
        if pin in drivers:
            return read(drivers[pin])
        name, port = pin.split('.')
        check(port == 'out', f'Undriven pin: {pin}')
        component = sheet['components'][name]
        kind = component['type']
        if kind == 'Const':
            value = mask * component['attributes']['Value']
        elif kind == 'Not':
            value = mask ^ read(name+'.in')
        elif kind == 'Multiplexer':
            s = read(name+'.sel')
            value = (s & read(name+'.in_1')) | ((mask ^ s) & read(name+'.in_0'))
        else:
            a, b = read(name+'.In_1'), read(name+'.In_2')
            value = {'And': a&b, 'Or': a|b, 'XOr': a^b, 'NAnd': mask^(a&b),
                     'NOr': mask^(a|b), 'XNOr': mask^(a^b)}[kind]
        env[pin] = value
        return value
    return read(output+'.in')


def all_functions(exhaustive):
    total = restricted = 0
    for n in range(1, 5 if exhaustive else 4):
        names = list('ABCD'[:n])
        patterns = [format(i, f'0{n}b') for i in range(1 << n)]
        for fn in range(1 << (1 << n)):
            rows = [{'when': w, 'out': str(fn >> i & 1)} for i,w in enumerate(patterns)]
            spec = dict(kind='truth', inputs=names, outputs=['Y'], rows=rows)
            sheet = synthesize(spec)
            check(evaluate(sheet, names, 'Y') == fn, f'Incorrect function {fn} on {n} bits')
            total += 1
            if n == 3:
                for gates in [['NAnd'], ['NOr'], ['And','Or','Not']]:
                    allowed = ['In','Out', *gates]
                    g = synthesize(spec, 'gates', allowed)
                    check(all(p['type'] in allowed for p in g['components'].values()), 'Gate restriction')
                    check(evaluate(g, names, 'Y') == fn, f'Incorrect mapping {gates} for {fn}')
                    restricted += 1
        print(f'Checked every {n}-input Boolean function.', flush=True)
    return {'functions': total, 'restricted_mappings': restricted}


HALF = dict(kind='truth', inputs=['A','B'], outputs=['S','C'],
            rows=[dict(when=x, out=y) for x,y in zip(['00','01','10','11'],['00','10','10','01'])])
FSM = dict(kind='fsm', inputs=['button'], outputs=['pulse'], clock='clk', states=['low','high'],
           reset={'port':'rst','state':'low','outputs':'0'},
           rows=[dict(state=s, when=w, next='high' if w == '1' else 'low', out=str(int(s == 'low' and w == '1')))
                 for s,w in product(['low','high'], '01')])


def offline():
    g = synthesize(HALF)
    check(evaluate(g, ['A','B'], 'S') == 6 and evaluate(g, ['A','B'], 'C') == 8, 'Half adder')
    reject('overlap', lambda: synthesize(dict(HALF, rows=HALF['rows']*2)))
    reject('Missing', lambda: synthesize(dict(HALF, rows=HALF['rows'][:3])))
    reject('allowed', lambda: synthesize(HALF, 'gates', ['In','Out','Not']))
    check(all(SIGNAL.fullmatch(x) for x in ['C_{i-1}','~OE','P<Q','1A','输入']), 'Literal names')
    check(not any(SIGNAL.fullmatch(x) for x in ['A B','/1','a#b']), 'Ambiguous literal names')
    ports = dict(A=[('In',1)], S=[('Out',1)], C=[('Out',1)])
    v = vector_evidence(ports, ['A','S','C'], [['0','0','X'],['0','0','X'],['1','1','Z'],['Z','1','0']])
    check(v['assertions'] == {'S':4, 'C':2} and v['binary_inputs']['checked_distinct'] == {'S':2,'C':1},
          'X, Z and duplicate vectors')
    bad = {'x.dig': {'components': {'a': {'type':'In','attributes':{'bits':4}}}}}
    reject('Bits', lambda: check_attributes(bad, {'In': {'Bits': {'type':'Integer','min':1,'max':64}}}))
    _,_,_,words,rows = expand(FSM)
    check(reachability(FSM, words, rows) == {'low':[], 'high':['1']}, 'FSM shortest prefixes')
    item = requirement_candidates('input D[0:7] active-low', 'task.txt')['items'][0]
    check(item['bus_hints'][0]['bits'] == 8 and item['status'] == 'review', 'Bus width hint')
    bar = ET.Element(M+'bar')
    ET.SubElement(ET.SubElement(bar, M+'e'), M+'t').text = 'RST'
    check(equation(bar) == 'overline(RST)', 'OMML overline')
    spec = dict(model='fifo',clock='clk',depth=1,signals=dict(reset='r',write='w',read='p',din='d',dout='q',read_valid='v'),
                operations=[{'reset':True},{'push':9},{'pop':True},{}], read_latency=[0,1])
    event = fifo(spec)['events'][0]
    check(event['windows'] == [[3,4]] and event['expect'] == [{'q':9}], 'FIFO timing')
    reject('read_latency', lambda: fifo(dict(spec, read_latency=[2,1])))
    data = dict(intervals=[dict(start=0,end=1,steps=0),dict(start=1,end=3,steps=2)],
                samples=[dict(step=i,changes={'Q':q}) for i,q in enumerate(['00','01','11'])])
    check(not summarize(data, [dict(row=n,expected={}) for n in (1,2)], ['Q'], ['Q'])['glitches'],
          'Changes on different bits are not a glitch')


def native(root, args):
    records = []
    def put(name, obj):
        file = root/name
        if isinstance(obj, str):
            file.write_text(obj, encoding='utf-8')
        else:
            dp.save_new(file, obj)
        return file

    def run(label, *argv, failure=None):
        log = io.StringIO()
        command = [*map(str,argv), '--jar',str(args.jar), '--java',args.java, '--timeout',str(args.timeout)]
        with redirect_stdout(log), redirect_stderr(log):
            cmd = dp.parser().parse_args(command)
            try:
                cmd.run(cmd)
            except ValueError as exc:
                if failure is None or failure not in str(exc):
                    raise AssertionError(f'{label}: {exc}\n{log.getvalue()[-1800:]}') from exc
            else:
                check(failure is None, f'{label}: expected {failure!r}, command passed')
        print(f'OK  {label}', flush=True)
        records.append({'case':label, 'expected':'rejection' if failure else 'pass'})

    def design(name, sheet):
        return put(name+'.json', {'main':'main.dig', 'sheets':{'main.dig':sheet}})

    contract = put('ports.json', {'ports':[dict(name=n, bits=1, direction='input' if n in 'AB' else 'output')
                                          for n in 'ABSC'], 'constraints':dict(max_devices=2, allowed_types=['And','XOr'])})
    table = put('half.txt', 'A B S C\n'+''.join(f'{a} {b} {(a+b)%2} {(a+b)//2}\n' for a,b in product(range(2),repeat=2)))
    weak = put('sum.txt', 'A B S\n0 0 0\n0 1 1\n1 0 1\n1 1 0\n')
    main = root/'adder/main.dig'
    run('native build', 'build',design('half',{'behavior':HALF}), '--out',main.parent,'--interface',contract,
        '--optimize-layout','--report',root/'build.json')
    original = digest(main)
    run('all binary inputs', 'verify',main,'--tests',table,'--require-complete','--report',root/'verify.json')
    run('unobserved carry', 'verify',main,'--tests',weak,'--require-all-outputs',failure='unmasked assertion')
    run('upstream trace', 'explain',main,'--output','S','--report',root/'sum.json')
    check(any(p['kind']=='XOr' for p in dp.document(root/'sum.json')['fanin']['nodes']), 'Missing XOr on sum path')
    run('test the tests', 'mutation-test',main,'--tests',weak,'--suggest','--report',root/'weak.json')
    report = dp.document(root/'weak.json')
    check(not report['all_detected'] and report['summary']['survived']==1, 'Expected survivor')
    witness = put('witness.json', next(v['witness'] for v in report['variants'] if 'witness' in v))
    run('binary witness', 'verify',main,'--peripherals',witness)
    run('full detection', 'mutation-test',main,'--tests',table,'--require-all','--report',root/'full.json')
    check(digest(main)==original, 'Source modified during fault checks')

    tree = ET.parse(main)
    gate = next(e for e in tree.findall('visualElements/visualElement') if e.findtext('elementName') == 'XOr')
    gate.find('elementName').text = 'Or'
    broken = root/'broken.dig'
    tree.write(broken,encoding='utf-8',xml_declaration=True)
    run('bad logic', 'compare',main,broken,'--report',root/'delta.json','--replay-out',root/'different.json',
        failure='found a difference')
    check('devices' in dp.document(root/'delta.json')['structure']['sheets'][0]['changes'], 'Unreported device change')
    run('counterexample on original', 'verify',main,'--peripherals',root/'different.json')
    run('counterexample on changed logic', 'verify',broken,'--peripherals',root/'different.json',failure='observed')
    tree = ET.parse(main)
    marker = ET.fromstring('<visualElement><elementName>Testcase</elementName><elementAttributes>'
                            '<entry><string>Label</string><string>deliberate mismatch</string></entry>'
                            '<entry><string>Testdata</string><testData><dataString>A B S C\n1 1 1 1\n'
                            '</dataString></testData></entry></elementAttributes><pos x="0" y="0"/></visualElement>')
    tree.find('visualElements').append(marker)
    conflict = root/'conflict.dig'
    tree.write(conflict,encoding='utf-8',xml_declaration=True)
    run('explicit external', 'verify',conflict,'--tests',table,'--test-source','external','--expect-tests','1')
    run('conflicting sources', 'verify',conflict,'--tests',table,'--test-source','both','--report',root/'both.json',
        failure='embedded:')
    sources = dp.document(root/'both.json')['sources']
    check(sources['external']['status']=='passed' and sources['embedded']['status']=='failed', 'Source independence')
    suite = put('suite.json',{'checks':[dict(id='HA',sheet='main.dig',tests='half.txt',interface='ports.json',
                                              require_complete=True)]})
    run('extracted regression', 'package',main,'--out',root/'delivery.zip','--suite',suite,'--suite-report',root/'zip.json')
    with ZipFile(root/'delivery.zip') as archive:
        check(archive.namelist()==['main.dig'], 'Unexpected extra ZIP members')
    check(dp.document(root/'zip.json')['reused']==0, 'Cache reused during delivery')
    bad = put('bad.json',{'checks':[dict(sheet='main.dig',tests='wrong.txt')]})
    put('wrong.txt','A B S C\n1 1 1 1\n')
    run('block bad delivery','package',main,'--out',root/'bad.zip','--suite',bad,failure='S expected')
    check(not (root/'bad.zip').exists(),'Failed archive was published')

    hazard = design('hazard',dict(components={k:dict(type=t) for k,t in
                                             [('A','In'),('inv','Not'),('join','Or'),('Y','Out')]},
              nets={'a':['A.out','inv.in','join.In_1'],'b':['inv.out','join.In_2'],'y':['join.out','Y.in']}))
    run('hazard circuit', 'build',hazard,'--out',root/'hazard')
    levels = put('hazard.txt','A Y\n1 1\n0 1\n1 1\n0 1\n')
    run('transient detection','timing',root/'hazard/main.dig','--tests',levels,'--report',root/'microsteps.json',
        '--vcd',root/'hazard.vcd','--fail-on-glitch',failure='multiple changes')
    trace = dp.document(root/'microsteps.json')
    check(not trace['mismatches'] and len(trace['glitches'])==2, 'Expected clean settled outputs and two glitches')

    run('FSM build','build',design('fsm',{'behavior':FSM}),'--out',root/'fsm','--require-reachable','--report',root/'fsm-report.json')
    check(dp.document(root/'fsm-report.json')['native_behavior']['main.dig']['tested_transitions']==4, 'FSM paths')
    running = dict(clock='clk',inputs=['button','rst'],outputs=['pulse'],
                   cycles=[dict(drive=dict(button=1,rst=int(i==0)),rising=dict(pulse=int(i==1))) for i in range(3)])
    run('clocked observation','timing',root/'fsm/main.dig','--cycles',put('cycles.json',running),
        '--report',root/'edges.json','--vcd',root/'edges.vcd')
    running['cycles'][2]['rising']['pulse']=1
    run('wrong edge','verify',root/'fsm/main.dig','--cycles',put('wrong-cycles.json',running),
        '--report',root/'failed-edge.json',failure='Cycle 3 rising')
    check(digest(main)==original, 'Source unexpectedly modified')
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar',type=Path,help='Enable native Digital regression tests')
    parser.add_argument('--java',default=os.getenv('DIGITAL_JAVA','java'))
    parser.add_argument('--timeout',type=float,default=45)
    parser.add_argument('--exhaustive',action='store_true',help='Also enumerate all 65536 four-input functions')
    parser.add_argument('--demo-out',type=Path,help='Keep native examples and expected failures in a new directory')
    args = parser.parse_args()
    if args.demo_out and (not args.jar or args.demo_out.exists() or not args.demo_out.parent.is_dir()):
        parser.error('--demo-out requires --jar and a new directory under an existing parent.')
    if args.jar:
        args.jar = dp.existing_file(args.jar)
    offline()
    result = all_functions(args.exhaustive)
    print(f"Offline checks passed for {result['functions']} functions and {result['restricted_mappings']} restricted mappings.")
    if args.jar:
        with TemporaryDirectory(prefix='digital-selftest-') as folder:
            root = Path(folder) if not args.demo_out else args.demo_out.resolve()
            if args.demo_out:
                root.mkdir()
            result['native'] = native(root,args)
            dp.save_new(root/'results.json',result)
            print(f"Native checks passed: {len(result['native'])} scenarios including expected failures.")
            if args.demo_out:
                print(f'Examples and counterexamples: {root}')


if __name__ == '__main__':
    main()
