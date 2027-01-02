"""动作库的关节运动、常见参与肌肉与分层示意，依据及边界见 docs/MUSCLE_ATLAS.md。

每块肌肉只属于一个汇总项。亲本与子项不叠加，左右侧也不重复计组。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Muscle:
    key: str
    name: str
    group: str
    layer: str
    parent: str
    function: str


# Grouping for the surface/deep drawings. Consolidated keys retain the old report API.
MUSCLES = (
    Muscle("pec-clavicular", "胸大肌锁骨部", "胸部", "surface", "pectoralis-major", "协助肩屈曲和水平内收"),
    Muscle("pec-sternal", "胸大肌胸肋部", "胸部", "surface", "pectoralis-major", "使上臂内收、水平内收和内旋"),
    Muscle("serratus-anterior", "前锯肌", "胸部", "surface", "", "使肩胛前伸、上回旋并贴近胸廓"),
    Muscle("pec-minor", "胸小肌", "胸部", "deep", "", "协调肩胛前移、下压和前倾"),
    Muscle("anterior-deltoid", "三角肌前束", "肩部", "surface", "", "肩屈曲、水平内收"),
    Muscle("lateral-deltoid", "三角肌中束", "肩部", "surface", "", "使上臂外展"),
    Muscle("posterior-deltoid", "三角肌后束", "肩部", "surface", "", "伸肩、水平外展，辅助外旋"),
    Muscle("supraspinatus", "冈上肌", "肩袖", "deep", "", "协助肩外展和稳定肱骨头"),
    Muscle("infraspinatus", "冈下肌", "肩袖", "deep", "", "上臂外旋，稳定肱骨头"),
    Muscle("teres-minor", "小圆肌", "肩袖", "deep", "", "协助肩外旋和稳定肱骨头"),
    Muscle("subscapularis", "肩胛下肌", "肩袖", "deep", "", "上臂内旋，稳定肱骨头"),
    Muscle("trap-upper", "斜方肌上束", "背部", "surface", "trapezius", "肩胛上提，参与上回旋"),
    Muscle("trap-middle", "斜方肌中束", "背部", "surface", "trapezius", "肩胛后缩"),
    Muscle("trap-lower", "斜方肌下束", "背部", "surface", "trapezius", "肩胛下压，参与上回旋"),
    Muscle("rhomboid-minor", "小菱形肌", "背部", "deep", "rhomboids", "肩胛后缩、下回旋"),
    Muscle("rhomboid-major", "大菱形肌", "背部", "deep", "rhomboids", "肩胛后缩，使肩胛贴近胸廓"),
    Muscle("levator-scapulae", "肩胛提肌", "背部", "deep", "", "提肩胛，参与下回旋"),
    Muscle("teres-major", "大圆肌", "背部", "surface", "", "伸肩、内收和内旋"),
    Muscle("latissimus-dorsi", "背阔肌", "背部", "surface", "", "伸肩、内收和内旋"),
    Muscle("erector-spinae", "竖脊肌群", "背部", "surface", "", "伸展脊柱，抵抗躯干前屈"),
    Muscle("multifidus", "多裂肌", "背部", "deep", "", "协助稳定脊柱节段"),
    Muscle("biceps-long", "肱二头肌长头", "上臂", "surface", "biceps-brachii", "屈肘、前臂旋后，跨过肩关节"),
    Muscle("biceps-short", "肱二头肌短头", "上臂", "surface", "biceps-brachii", "屈肘和前臂旋后"),
    Muscle("brachialis", "肱肌", "上臂", "deep", "", "屈肘，不依赖前臂旋后"),
    Muscle("triceps-long", "肱三头肌长头", "上臂", "surface", "triceps-brachii", "伸肘，也可协助伸肩"),
    Muscle("triceps-lateral", "肱三头肌外侧头", "上臂", "surface", "triceps-brachii", "伸肘"),
    Muscle("triceps-medial", "肱三头肌内侧头", "上臂", "deep", "triceps-brachii", "伸肘"),
    Muscle("brachioradialis", "肱桡肌", "前臂", "surface", "", "屈肘，尤其在前臂中立位"),
    Muscle("wrist-flexors", "腕屈肌群", "前臂", "surface", "forearm-flexors", "屈腕并协助维持手腕位置"),
    Muscle("finger-flexors", "指屈肌群", "前臂", "deep", "forearm-flexors", "屈指，维持握持"),
    Muscle("wrist-extensors", "腕伸肌群", "前臂", "surface", "", "伸腕，握持时稳定手腕"),
    Muscle("rectus-abdominis", "腹直肌", "核心", "surface", "", "屈躯干，抵抗腰椎过伸"),
    Muscle("external-oblique", "腹外斜肌", "核心", "surface", "obliques", "躯干侧屈、向对侧旋转"),
    Muscle("internal-oblique", "腹内斜肌", "核心", "deep", "obliques", "躯干侧屈、向同侧旋转"),
    Muscle("transversus", "腹横肌", "核心", "deep", "", "张紧腹壁，协助躯干稳定"),
    Muscle("quadratus-lumborum", "腰方肌", "核心", "deep", "", "躯干侧屈并稳定骨盆"),
    Muscle("gluteus-maximus", "臀大肌", "髋部", "surface", "", "伸髋、髋外旋"),
    Muscle("gluteus-medius", "臀中肌", "髋部", "surface", "", "髋外展，单脚支撑时控制骨盆"),
    Muscle("gluteus-minimus", "臀小肌", "髋部", "deep", "", "协助髋外展、内旋及骨盆稳定"),
    Muscle("tensor-fasciae", "阔筋膜张肌", "髋部", "surface", "", "协助髋屈曲、外展、内旋"),
    Muscle("iliopsoas", "髂腰肌", "髋部", "deep", "hip-flexors", "屈髋，参与腰盆控制"),
    Muscle("piriformis", "梨状肌", "髋部", "deep", "", "伸髋位参与外旋，作用随髋角度改变"),
    Muscle("adductor-magnus", "大收肌", "大腿", "deep", "adductors", "髋内收，后部参与伸髋"),
    Muscle("adductor-longus", "长收肌", "大腿", "surface", "adductors", "髋内收，参与髋部控制"),
    Muscle("gracilis", "股薄肌", "大腿", "surface", "adductors", "髋内收并协助屈膝"),
    Muscle("sartorius", "缝匠肌", "大腿", "surface", "hip-flexors", "屈髋、髋外旋和屈膝"),
    Muscle("rectus-femoris", "股直肌", "大腿", "surface", "quadriceps", "伸膝、屈髋，跨髋膝两关节"),
    Muscle("vastus-lateralis", "股外侧肌", "大腿", "surface", "quadriceps", "伸膝"),
    Muscle("vastus-medialis", "股内侧肌", "大腿", "surface", "quadriceps", "伸膝，参与髌骨控制"),
    Muscle("vastus-intermedius", "股中间肌", "大腿", "deep", "quadriceps", "位于股直肌深面，伸膝"),
    Muscle("femoris-long", "股二头肌长头", "大腿", "surface", "hamstrings", "伸髋、屈膝，屈膝时可外旋小腿"),
    Muscle("femoris-short", "股二头肌短头", "大腿", "deep", "hamstrings", "屈膝，只跨膝关节"),
    Muscle("semitendinosus", "半腱肌", "大腿", "surface", "hamstrings", "伸髋、屈膝，屈膝时可内旋小腿"),
    Muscle("semimembranosus", "半膜肌", "大腿", "deep", "hamstrings", "伸髋、屈膝，屈膝时可内旋小腿"),
    Muscle("gastroc-medial", "腓肠肌内侧头", "小腿", "surface", "gastrocnemius", "踝跖屈，辅助屈膝"),
    Muscle("gastroc-lateral", "腓肠肌外侧头", "小腿", "surface", "gastrocnemius", "踝跖屈，辅助屈膝"),
    Muscle("soleus", "比目鱼肌", "小腿", "deep", "", "踝跖屈，不跨膝关节"),
    Muscle("tibialis-anterior", "胫骨前肌", "小腿", "surface", "", "踝背屈、足内翻"),
    Muscle("tibialis-posterior", "胫骨后肌", "小腿", "deep", "", "足内翻，协助跖屈及支撑足弓"),
    Muscle("fibularis-longus", "腓骨长肌", "小腿", "surface", "", "足外翻，协助维持足弓和踝稳定"),
    Muscle("extensor-digitorum", "趾长伸肌", "小腿", "surface", "", "伸趾，协助踝背屈"),
)

BY_KEY = {m.key: m for m in MUSCLES}

# A role describes the usual variant. It does not rank individual heads by their EMG.
PEC = "pec-sternal pec-clavicular"
TRI = "triceps-long triceps-lateral triceps-medial"
BI = "biceps-long biceps-short"
CUFF = "supraspinatus infraspinatus teres-minor subscapularis"
RHOMB = "rhomboid-major rhomboid-minor"
ROTATE = "trap-upper trap-lower serratus-anterior"
GRIP = "finger-flexors wrist-flexors wrist-extensors"
LUMBAR = "erector-spinae multifidus transversus"
OBLIQUE = "external-oblique internal-oblique"
HIPS = "gluteus-medius gluteus-minimus"
VASTI = "vastus-medialis vastus-lateralis vastus-intermedius"
HAMS = "femoris-long semitendinosus semimembranosus"
CALF = "gastroc-lateral gastroc-medial"
ANKLE = "tibialis-posterior fibularis-longus"
ELBOW = f"{BI} brachialis brachioradialis"


@dataclass(frozen=True)
class Pattern:
    action: str
    primary: str
    assist: str = ""
    stabilize: str = ""
    count: bool = True

    def roles(self):
        return {"primary": self.primary.split(), "assist": self.assist.split(),
                "stabilize": self.stabilize.split()}


_PATTERNS = (
    ((4,), Pattern("平推时上臂水平内收、肘伸直。握距和触胸位置会改变分工。",
                   PEC, f"anterior-deltoid {TRI}", f"{CUFF} {RHOMB} trap-middle {GRIP}")),
    ((28,), Pattern("地面限制上臂下落，推起仍靠水平内收和伸肘。",
                    PEC, f"anterior-deltoid {TRI}", f"{CUFF} {GRIP}")),
    ((40,), Pattern("窄握时更突出伸肘，胸大肌仍参与推起。握距不同，贡献也会变。",
                    TRI, f"{PEC} anterior-deltoid", f"{CUFF} {RHOMB} trap-middle {GRIP}")),
    ((15, 16), Pattern("推离地面靠水平内收和伸肘，肩胛随上身前伸。",
                       PEC, f"anterior-deltoid {TRI} serratus-anterior", f"{CUFF} rectus-abdominis {OBLIQUE}")),
    ((57,), Pattern("向前推掷时肩水平内收、肘伸直，出手时肩胛前伸。",
                    PEC, f"{TRI} anterior-deltoid serratus-anterior", f"{CUFF} {OBLIQUE}")),
    ((43,), Pattern("上臂靠近身体，主要靠伸肘将绳索下压。", TRI, "", f"{GRIP} latissimus-dorsi")),
    ((60,), Pattern("保持肘伸直，肩胛向前绕过胸廓。", "serratus-anterior", "", f"{TRI} {CUFF} rectus-abdominis pec-minor")),
    ((9, 45), Pattern("拉向躯干时伸肩、屈肘，肩胛后缩。肘外展越多，后肩参与可能越明显。",
                      f"latissimus-dorsi trap-middle {RHOMB}", f"posterior-deltoid teres-major {ELBOW}",
                      f"{CUFF} {GRIP} erector-spinae trap-lower")),
    ((6, 29), Pattern("伸肩、屈肘并让肩胛后缩，躯干控制前倾和旋转。支撑姿势会改变腰背负担。",
                      f"latissimus-dorsi trap-middle {RHOMB}", f"posterior-deltoid teres-major {ELBOW}",
                      f"{CUFF} {GRIP} {LUMBAR} {OBLIQUE}")),
    ((8, 44), Pattern("上臂从头顶向躯干内收、后拉，伴随屈肘和肩胛下压。",
                      "latissimus-dorsi", f"teres-major trap-lower {ELBOW} {RHOMB}", f"{CUFF} {GRIP} rectus-abdominis")),
    ((41,), Pattern("肘角度基本固定，上臂从身前向下伸展。", "latissimus-dorsi",
                    "teres-major posterior-deltoid triceps-long", f"{GRIP} {CUFF} rectus-abdominis")),
    ((7, 30), Pattern("上举涉及肩屈曲和外展、伸肘及肩胛上回旋。", "anterior-deltoid",
                      f"lateral-deltoid {TRI} {ROTATE} supraspinatus", f"{GRIP} infraspinatus teres-minor subscapularis transversus")),
    ((31, 85), Pattern("上臂外展，冈上肌协助抬臂，前锯肌与斜方肌协调肩胛上回旋。拉力方向会影响各角度的阻力。", "lateral-deltoid",
                       f"supraspinatus {ROTATE}", f"infraspinatus teres-minor subscapularis {GRIP}")),
    ((34, 84), Pattern("上臂向两侧水平展开。肩胛后缩幅度会影响中背部参与。",
                       "posterior-deltoid", f"trap-middle {RHOMB}", f"{CUFF} {GRIP}")),
    ((42,), Pattern("面拉以水平外展和肩胛后缩为主。末端主动外旋时肩袖参与更明显。",
                    "posterior-deltoid trap-middle", f"{RHOMB} infraspinatus teres-minor {ELBOW}",
                    f"{GRIP} trap-lower supraspinatus subscapularis")),
    ((47, 83), Pattern("以上臂靠近身体的肩外旋为例。肘和肩的位置会改变后束与肩袖的分工。",
                       "infraspinatus teres-minor", "posterior-deltoid", "supraspinatus subscapularis trap-middle rhomboid-major")),
    ((32, 39, 48), Pattern("屈肘并维持前臂旋后，肱肌也参与屈肘。", f"{BI} brachialis", "brachioradialis", GRIP)),
    ((33,), Pattern("中立握屈肘，肱桡肌与肱肌参与，肱二头肌仍协助。", "brachioradialis brachialis", BI, GRIP)),
    ((11,), Pattern("胸廓向骨盆靠近，躯干屈曲。", "rectus-abdominis", OBLIQUE, "transversus")),
    ((86,), Pattern("双手前推时躯干抵抗侧向拉力带来的旋转。", OBLIQUE,
                    "transversus multifidus", "rectus-abdominis gluteus-maximus anterior-deltoid")),
    ((18,), Pattern("对侧手脚伸展时腹壁抵抗腰部过伸和旋转。", "rectus-abdominis", f"{OBLIQUE} transversus", "multifidus iliopsoas")),
    ((19,), Pattern("对侧手脚抬起，腰背维持躯干位置并抵抗旋转。", "erector-spinae multifidus",
                    f"gluteus-maximus {OBLIQUE} anterior-deltoid", f"transversus {HIPS} serratus-anterior")),
    ((20,), Pattern("静态支撑以抵抗躯干过伸为主，前锯肌协助肩胛稳定。", "rectus-abdominis",
                    f"{OBLIQUE} transversus", "serratus-anterior gluteus-maximus quadratus-lumborum")),
    ((21,), Pattern("支撑侧抵抗躯干侧屈与骨盆下沉。", f"{OBLIQUE} quadratus-lumborum",
                    HIPS, "serratus-anterior transversus")),
    ((59,), Pattern("抬膝时屈髋，支撑侧控制骨盆。", "iliopsoas", "rectus-femoris sartorius rectus-abdominis", f"{HIPS} transversus")),
    ((1, 13, 27, 37), Pattern("蹲起同时伸膝和伸髋。深度与躯干角度会改变臀大肌、大收肌和股四头肌的分工。",
                              VASTI, "rectus-femoris gluteus-maximus adductor-magnus", f"{HIPS} {LUMBAR} {OBLIQUE} {ANKLE}")),
    ((49,), Pattern("腿举以伸膝、伸髋为主。踏板位置、活动幅度会影响髋膝分工。",
                    VASTI, "rectus-femoris gluteus-maximus adductor-magnus", "soleus gluteus-medius")),
    ((3, 17, 80), Pattern("前腿蹬起伸膝、伸髋。单腿支撑时臀中肌协助控制骨盆。",
                          f"{VASTI} gluteus-maximus", "rectus-femoris adductor-magnus gluteus-medius",
                          f"gluteus-minimus adductor-longus piriformis {LUMBAR} {ANKLE}")),
    ((14, 38), Pattern("屈膝位伸髋，臀大肌为主。脚跟与髋的距离会影响大腿后侧参与。", "gluteus-maximus",
                       f"{HAMS} adductor-magnus", f"{HIPS} {OBLIQUE} transversus")),
    ((46,), Pattern("侧移时外展髋部，支撑侧控制骨盆倾斜。", HIPS, "tensor-fasciae gluteus-maximus", f"piriformis {ANKLE}")),
    ((2, 35, 56), Pattern("髋铰链以伸髋为主。股二头肌短头只跨膝关节，不按伸髋计组。",
                          f"{HAMS} gluteus-maximus", "adductor-magnus", f"{LUMBAR} {GRIP} latissimus-dorsi {OBLIQUE}")),
    ((5, 55), Pattern("起拉时伸膝、伸髋，躯干抵抗前屈，手指维持握持。", "gluteus-maximus",
                      f"{HAMS} {VASTI} rectus-femoris adductor-magnus", f"{LUMBAR} {GRIP} latissimus-dorsi trap-upper")),
    ((50,), Pattern("小腿向前抬起完成伸膝，股四头肌各部共同参与。", f"{VASTI} rectus-femoris")),
    ((51, 65), Pattern("屈膝时股二头肌长、短头都参与。坐姿和俯卧位会改变跨髋肌肉的起始长度。",
                       f"{HAMS} femoris-short", f"{CALF} gracilis sartorius", "transversus")),
    ((22,), Pattern("以直膝提踵为例，腓肠肌和比目鱼肌一起跖屈抬起脚跟。", f"{CALF} soleus", "", ANKLE)),
    ((24, 63), Pattern("踝跖屈蹬地，落地时小腿后侧参与控制踝背屈。膝屈曲幅度会影响分工。", CALF, "soleus", ANKLE)),
    ((66,), Pattern("屈膝时腓肠肌缩短，参与通常减少。比目鱼肌在直膝和屈膝时都负责跖屈。", "soleus", CALF, ANKLE)),
    ((67,), Pattern("前脚掌上抬使踝背屈，趾长伸肌协助。", "tibialis-anterior", "extensor-digitorum", "fibularis-longus")),
    ((64,), Pattern("连续侧向蹬地和落地，需要踝跖屈与髋外展控制。", f"{CALF} gluteus-medius",
                    f"soleus {VASTI}", f"{ANKLE} gluteus-minimus")),
    ((23,), Pattern("蹬地离地时伸髋、伸膝和踝跖屈，落地时控制屈曲。", f"{VASTI} gluteus-maximus",
                    f"rectus-femoris {CALF} soleus", f"{HIPS} {ANKLE} {LUMBAR}")),

    ((82,), Pattern("冲刺支撑期伸髋、蹬地，摆动期屈髋，后侧肌群参与减速。", f"gluteus-maximus {HAMS}",
                    f"{VASTI} {CALF} soleus iliopsoas", f"{HIPS} {ANKLE} {LUMBAR}")),
    ((36, 79), Pattern("持续握持负重，肩带和躯干抵抗下沉、侧屈。", "finger-flexors wrist-flexors",
                       f"trap-upper {OBLIQUE}", f"wrist-extensors {HIPS} {LUMBAR} quadratus-lumborum levator-scapulae")),
    ((76,), Pattern("交替蹬地推动雪橇，肩带维持前撑。", f"{VASTI} gluteus-maximus",
                    f"{CALF} soleus", f"{TRI} {LUMBAR} {HIPS} serratus-anterior")),
    ((77,), Pattern("以交替拉绳为例，伸肩、屈肘，手指维持握力。", "latissimus-dorsi finger-flexors",
                    f"{ELBOW} {RHOMB} trap-middle", f"{LUMBAR} {OBLIQUE} wrist-extensors")),
    ((78,), Pattern("推地、收腿再跳远，推起与蹬伸分属不同阶段。", f"{VASTI} {PEC}",
                    f"gluteus-maximus {TRI} {CALF} soleus", f"{LUMBAR} {ANKLE}")),
    ((81,), Pattern("蹲起时髋膝伸展，向上投球时举臂、伸肘。", VASTI, f"gluteus-maximus anterior-deltoid {TRI} {ROTATE}", LUMBAR)),

    # Endurance and mobility: explain the movement but never equate minutes with strength sets.
    ((10, 12, 25, 26, 68), Pattern("交替支撑、摆腿和蹬地，作用随步态阶段变化。", "gluteus-maximus soleus iliopsoas",
                                    f"{VASTI} {CALF} tibialis-anterior {HAMS}", f"{HIPS} {ANKLE}", False)),
    ((52, 53), Pattern("循环蹬伸和回收，关节负荷会受阻力与设备设置影响。", f"{VASTI} gluteus-maximus",
                       f"rectus-femoris {HAMS} {CALF} soleus iliopsoas", LUMBAR, False)),
    ((54,), Pattern("先以髋膝蹬伸，再后拉收桨，回桨时分工改变。", f"{VASTI} gluteus-maximus latissimus-dorsi",
                    f"{HAMS} {ELBOW} trap-middle {RHOMB}", f"{LUMBAR} {GRIP}", False)),
    ((58,), Pattern("蹬上台阶时伸髋、伸膝，单脚支撑时稳定骨盆。", f"{VASTI} gluteus-maximus",
                    f"rectus-femoris {CALF} soleus", f"{HIPS} {ANKLE}", False)),
    ((75,), Pattern("双臂下拉时伸肩、伸肘，躯干前屈参与发力。", "latissimus-dorsi rectus-abdominis",
                    f"teres-major {TRI} {OBLIQUE}", f"{GRIP} {HIPS}", False)),
    ((61,), Pattern("髋内外旋交替，屈髋角度、支撑方式会改变分工。仅示意主动转髋。", "gluteus-medius gluteus-minimus",
                    "piriformis gluteus-maximus tensor-fasciae sartorius adductor-longus", "transversus", False)),
    ((62,), Pattern("膝盖前移时踝背屈，屈膝使比目鱼肌被拉长。仅提示活动涉及区域。",
                    "", "", "soleus tibialis-posterior fibularis-longus", False)),
)
PATTERNS = {eid: pattern for ids, pattern in _PATTERNS for eid in ids}


def overview(roles):
    """Keep only the highest role per parent muscle for a set, regardless of head count."""
    seen = set()
    merged = {}
    for role in ("primary", "assist", "stabilize"):
        parents = []
        for key in roles[role]:
            name = BY_KEY[key].parent or key
            if name not in seen:
                parents.append(name)
                seen.add(name)
        merged[role] = parents
    return merged
