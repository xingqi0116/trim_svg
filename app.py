
import streamlit as st
import xml.etree.ElementTree as ET
import networkx as nx
from shapely.geometry import LineString, MultiLineString
from shapely.ops import unary_union
from io import BytesIO

st.set_page_config(page_title="SVG道路网络清理：打断 + 修剪", layout="wide")

SVG_NS = 'http://www.w3.org/2000/svg'
ET.register_namespace('', SVG_NS)

# ===================== 核心函数（改自用户脚本） =====================
def parse_svg_lines(file_bytes):
    lines = []
    tree = ET.ElementTree(ET.fromstring(file_bytes))
    root = tree.getroot()

    for line in root.findall(f'.//{{{SVG_NS}}}line'):
        try:
            x1 = float(line.get('x1')); y1 = float(line.get('y1'))
            x2 = float(line.get('x2')); y2 = float(line.get('y2'))
            lines.append(LineString([(x1, y1), (x2, y2)]))
        except (TypeError, ValueError):
            continue

    for polyline in root.findall(f'.//{{{SVG_NS}}}polyline'):
        points_str = polyline.get('points')
        if not points_str: 
            continue
        coords = []
        for point in points_str.strip().split():
            try:
                x, y = map(float, point.split(','))
                coords.append((x, y))
            except (TypeError, ValueError):
                continue
        if len(coords) >= 2:
            lines.append(LineString(coords))
    return lines

def build_noded_network(lines):
    noded_network = unary_union(lines)
    if isinstance(noded_network, LineString):
        segments = [noded_network]
    elif isinstance(noded_network, MultiLineString):
        segments = list(noded_network.geoms)
    else:
        segments = []
    return segments

def build_graph(segments, round_decimals=5):
    G = nx.Graph()
    node_map = {}
    node_id_counter = 0

    def get_node_id(point_coord):
        coord = (round(point_coord[0], round_decimals), round(point_coord[1], round_decimals))
        nonlocal node_id_counter
        if coord not in node_map:
            node_map[coord] = node_id_counter
            G.add_node(node_id_counter, pos=coord)
            node_id_counter += 1
        return node_map[coord]

    for segment in segments:
        p1 = segment.coords[0]; p2 = segment.coords[-1]
        u = get_node_id(p1); v = get_node_id(p2)
        if u != v:
            G.add_edge(u, v, weight=segment.length, geometry=segment)
    return G

def trim_dangles(graph, threshold):
    G = graph.copy()
    while True:
        dangle_nodes = [node for node, degree in G.degree() if degree == 1]
        if not dangle_nodes:
            break
        nodes_to_remove = []
        for node in dangle_nodes:
            try:
                neighbor = list(G.neighbors(node))[0]
                edge_data = G.get_edge_data(node, neighbor)
                if edge_data['weight'] < threshold:
                    nodes_to_remove.append(node)
            except IndexError:
                nodes_to_remove.append(node)
        if not nodes_to_remove:
            break
        G.remove_nodes_from(nodes_to_remove)
    return G

def save_svg_bytes(graph):
    root = ET.Element('svg', xmlns=SVG_NS, version='1.1')
    group = ET.SubElement(root, 'g', {'stroke':'black','stroke-width':'1','fill':'none'})
    count = 0
    for _, _, data in graph.edges(data=True):
        segment = data['geometry']
        points_str = ' '.join(f"{x},{y}" for x, y in segment.coords)
        ET.SubElement(group, 'polyline', {'points': points_str})
        count += 1
    tree = ET.ElementTree(root)
    buf = BytesIO()
    tree.write(buf, encoding='utf-8', xml_declaration=True)
    return buf.getvalue(), count

# ===================== Streamlit 界面 =====================
st.title("SVG 直线网络清理（自相交打断 + 悬挂线段修剪）")
st.caption("将 Illustrator 导出的单图层直线 SVG 进行拓扑打断与“短悬挂”清理，然后导出新的 SVG。")

uploaded = st.file_uploader("上传 SVG 文件（仅含 <line>/<polyline>）", type=["svg"])
col1, col2, col3 = st.columns([1,1,1])
with col1:
    threshold = st.number_input("修剪阈值 τ（同 SVG 坐标单位）", min_value=0.0, value=10.0, step=1.0)
with col2:
    decimals = st.slider("端点量化小数位（抗数值噪声）", 3, 8, 5)
with col3:
    show_preview = st.checkbox("预览输入/输出 SVG（实验性）", value=False)

if uploaded is not None:
    svg_bytes = uploaded.read()

    if show_preview:
        st.subheader("输入预览")
        st.markdown(svg_bytes.decode('utf-8'), unsafe_allow_html=True)

    with st.spinner("解析并拓扑打断中..."):
        lines = parse_svg_lines(svg_bytes)
        segments = build_noded_network(lines)

    st.success(f"已解析 {len(lines)} 条原始线；打断为 {len(segments)} 个线段。")
    st.write("🧮 选择参数后点击“开始处理”执行修剪。")

    if st.button("开始处理", type="primary"):
        with st.spinner("建图与修剪中..."):
            G = build_graph(segments, round_decimals=decimals)
            trimmed = trim_dangles(G, threshold)
            out_bytes, n_edges = save_svg_bytes(trimmed)

        st.success(f"完成。输出边数：{n_edges}；节点数：{trimmed.number_of_nodes()}。")
        st.download_button("下载输出 SVG", data=out_bytes, file_name="output_trimmed.svg", mime="image/svg+xml")

        if show_preview:
            st.subheader("输出预览")
            try:
                st.markdown(out_bytes.decode('utf-8'), unsafe_allow_html=True)
            except Exception:
                st.info("预览失败，但可正常下载。")
else:
    st.info("请先上传 SVG 文件。")
