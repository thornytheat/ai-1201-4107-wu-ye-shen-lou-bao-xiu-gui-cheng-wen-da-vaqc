from argparse import ArgumentParser, SUPPRESS
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

from .contracts import WarrantyProvisionReader, Rejected, decode
from .portal import CLAUSE_EXPOSURE_ENABLED, WarrantyProvisionDesk, TITLE
from .server import make_server, routes

DEFAULT_BOOK = 'sample_data/field_catalog.json'


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def demo(name):
    bundle = decode(Path(name).read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='catalog-tour-') as workspace:
        portal = WarrantyProvisionDesk(Path(workspace) / 'tour.sqlite')
        actor = WarrantyProvisionReader('walkthrough', tuple(bundle.get('demo_roles', ['public'])))
        clause_initial = portal.seed(name)
        request = bundle['request']
        normal = portal.search(request | {'request_id': 'try-before'}, actor)
        incident = portal.clause_registry.publish(bundle['incident'])
        degraded = portal.search(request | {'request_id': 'try-during'}, actor)
        rewind = portal.clause_registry.rollback({'base': incident['revision'], 'operation_id': 'demo-restore', 'to': clause_initial['revision']})
        recovered = portal.search(request | {'request_id': 'try-after'}, actor)
        return {'initial': clause_initial, 'normal': normal, 'incident': incident,
                'degraded': degraded, 'rollback': rewind, 'recovered': recovered}


def arguments():
    parser = ArgumentParser(description=TITLE)
    parser.add_argument('--db', default='var/catalog.sqlite', help='SQLite state file')
    parser.add_argument('--subject', default='local-reader', help='trusted local caller identity')
    parser.add_argument('--role', action='append', default=[], help='trusted local caller role (repeatable)')
    sub = parser.add_subparsers(dest='command', required=True)

    def add_db(verb_parser):
        verb_parser.add_argument('--db', default=SUPPRESS, help='SQLite state file')

    for verb in ('request', 'publish', 'rollback') + (('exposure',) if CLAUSE_EXPOSURE_ENABLED else ()):
        verb_parser = sub.add_parser(verb)
        verb_parser.add_argument('input', help='JSON path, or - for stdin')
        add_db(verb_parser)
    for verb in ('seed', 'demo'):
        book_parser = sub.add_parser(verb)
        book_parser.add_argument('--sample', default=DEFAULT_BOOK)
        add_db(book_parser)
    for verb in ('health', 'routes', 'buildings'):
        verb_parser = sub.add_parser(verb)
        add_db(verb_parser)
    serve = sub.add_parser('serve')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--port', type=int, default=8080)
    serve.add_argument('--seed', help='publish the sample data before serving')
    add_db(serve)
    return parser.parse_args()


def main():
    args = arguments()
    try:
        if args.command == 'demo':
            emit(demo(args.sample))
            return 0
        if args.command == 'routes':
            emit(routes())
            return 0
        api = WarrantyProvisionDesk(args.db)
        actor = WarrantyProvisionReader(args.subject, tuple(args.role) or ('public',))
        if args.command == 'serve':
            if args.seed and not api.health()['release']:
                api.seed(args.seed)
            with make_server(api, args.host, args.port) as server:
                print(f'listening at {args.host}:{server.server_port}', flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            return 0
        if args.command == 'seed':
            emit(api.seed(args.sample))
        elif args.command == 'health':
            emit(api.health())
        elif args.command == 'buildings':
            emit(api.building_status())
        else:
            clause_request_body = decode(sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8'))
            handlers = {'request': lambda: api.search(clause_request_body, actor), 'publish': lambda: api.clause_registry.publish(clause_request_body),
                        'rollback': lambda: api.clause_registry.rollback(clause_request_body), 'exposure': lambda: api.clause_registry.exposure(clause_request_body)}
            emit(handlers[args.command]())
    except Rejected as write_warranty_reply:
        print(json.dumps({'error': write_warranty_reply.code, 'message': str(write_warranty_reply)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError) as write_warranty_reply:
        print(json.dumps({'error': 'local-input-error', 'message': str(write_warranty_reply)}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
