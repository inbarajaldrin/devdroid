"""Literal-text PDF renderer fixture. Never interprets document source as code."""
import argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--source', required=True)
parser.add_argument('--output', required=True)
args = parser.parse_args()
text = Path(args.source).read_text()
escaped = text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
stream = ('BT /F1 12 Tf 50 750 Td ('+escaped.replace('\n', ') Tj 0 -16 Td (')+') Tj ET').encode('ascii')
objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
           b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
           b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
           b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
           b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream']
output = bytearray(b'%PDF-1.4\n')
offsets = [0]
for index, value in enumerate(objects, 1):
    offsets.append(len(output))
    output.extend(str(index).encode()+b' 0 obj\n'+value+b'\nendobj\n')
xref = len(output)
output.extend(b'xref\n0 6\n0000000000 65535 f \n')
for offset in offsets[1:]:
    output.extend(f'{offset:010d} 00000 n \n'.encode())
output.extend(b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+str(xref).encode()+b'\n%%EOF\n')
Path(args.output).write_bytes(output)
