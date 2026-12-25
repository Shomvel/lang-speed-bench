"""Multi-corpus SVG control paths and a direct scanline reference rasterizer."""
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import importlib.util
from pathlib import Path
import re
import struct
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

URL = "https://upload.wikimedia.org/wikipedia/commons/f/fd/Ghostscript_Tiger.svg"
SOURCE = "5211e169283f43ab8ad7ea7998d917d5fbb3c568ac85c1a0217e86792822684d"
INPUTS = {
    "tiger": "5dc961d70814d458872ffc18e39c07a28aa2e670d9769e7d18091cb097004dda",
    "cross": "3619ffacbf4b1fba918cc94dcb5e86617fd46712d2ffdb5ffc7398c125ddf86b",
}
SIZE = 960
HOT = ["blend_tiles", "rasterize", "raster2d"]

# Pinned multi-corpus SVG suites: (repo, commit, width, height, [(bin_name, upstream_path, sha256), ...])
CORPORA = {
    'noto-emoji-50': {
        "repo": 'googlefonts/noto-emoji',
        "commit": '3f09871afd5de7289104b2feb6192f5c196af32a',
        "size": (512, 512),
        "files": [
            ('noto_01.bin', '2D/svg/emoji_u1f35c.svg', '0d5502fc3b5713c607b3af1c43b958c845de8c804930039e2ec714c73c9c7e64'),
            ('noto_02.bin', '2D/svg/emoji_u1f389.svg', 'c223f1c536a0f225744e7ccc533425db85b175416dd5eee141cc332a99fcd2c2'),
            ('noto_03.bin', '2D/svg/emoji_u1f3c2_1f3ff.svg', '00110e5a97075d1c3fc1c0121c3d44b2e18aeec402769d194dc8587367c34d6f'),
            ('noto_04.bin', '2D/svg/emoji_u1f3c3_1f3fc_200d_2640_200d_27a1.svg', '1a43ccc9ebd87eea023a9e144bdcf4020e2d1e76bf3bb6e76a76444fa9af8ff0'),
            ('noto_05.bin', '2D/svg/emoji_u1f3c4_1f3fb_200d_2642.svg', 'a52107ab62e6740989a0df3248cc4a4d98fad7b2cc2df69807d8191e8c8cf7c8'),
            ('noto_06.bin', '2D/svg/emoji_u1f3ca_1f3fc_200d_2642.svg', '498ba8e66ea382af04f40f42decaac5b179f51ddd6df7b8c615e6bd49aecdc2a'),
            ('noto_07.bin', '2D/svg/emoji_u1f3ca_200d_2640.svg', '7c919304b1f7a574e223f7777c3da2e53ef975abe564e584e938274c563fd6f4'),
            ('noto_08.bin', '2D/svg/emoji_u1f3cc.svg', '82be71746f10fe78da63741e69be13736d659d84c8e85e518141bdf6ad55a3cb'),
            ('noto_09.bin', '2D/svg/emoji_u1f3df.svg', '5d60d6d3a71d45709f36f55374c31e8cfc1da0da4346cb871441695ad0198f78'),
            ('noto_10.bin', '2D/svg/emoji_u1f40a.svg', '9ad8361c1b468e24f49d940f6378507bb4cb3db7860f4d53c9c75ed543b41c34'),
            ('noto_11.bin', '2D/svg/emoji_u1f468_1f3fb_200d_1f430_200d_1f468_1f3fd.svg', 'f2a9a06c69fcad296389cb8633176a3cb5d33013b8c07006cef9a4efc5caad03'),
            ('noto_12.bin', '2D/svg/emoji_u1f468_1f3fb_200d_2764_200d_1f468_1f3fb.svg', '4bb0460fad2c28f9026f123b5ad2798a4e3ab9a3f926a4fabfa2ff0e659cbc7f'),
            ('noto_13.bin', '2D/svg/emoji_u1f468_1f3fc_200d_1f91d_200d_1f468_1f3fe.svg', 'a947b18d2b2314d4ca48a72980f72498567a7c324de879e2f85408606ef84b8b'),
            ('noto_14.bin', '2D/svg/emoji_u1f468_1f3fc_200d_2764_200d_1f468_1f3fc.svg', 'acb45fe942817cd4dcf27153154d3a09ee05ef5ad25f46d1ea33ce2ef17b5291'),
            ('noto_15.bin', '2D/svg/emoji_u1f468_1f3fd_200d_1f373.svg', 'd8195fa0ad47991bce7718da20474fc3a4058cdb755601d0dad33129ebf9f5fd'),
            ('noto_16.bin', '2D/svg/emoji_u1f468_1f3fd_200d_1f9bd_200d_27a1.svg', 'd3062a172ec90d0367b3c134687c9c3a918b1177ab20ff7c7f761d5f205fb5f3'),
            ('noto_17.bin', '2D/svg/emoji_u1f468_1f3fd_200d_1faef_200d_1f468_1f3fc.svg', 'f5f0037d6795304b2f296bdca1d062499f83e3303d25f1f16dfb648ef131e412'),
            ('noto_18.bin', '2D/svg/emoji_u1f468_1f3ff_200d_1f9b3.svg', '04d379179c479805b4b7556cc37f967d2a9f5b1f2903d7f1a86644c90b8e7109'),
            ('noto_19.bin', '2D/svg/emoji_u1f468_200d_1f3a8.svg', '287735437b406580b6e50a9d1a6d8c4089689e37375978b8d7ec3b83b98f7b7d'),
            ('noto_20.bin', '2D/svg/emoji_u1f469_1f3fb_200d_1f3a4.svg', '80cc584c0c592c7cf535b2b882d2df4f1ae277c5dc99b7049ea2438ed5752429'),
            ('noto_21.bin', '2D/svg/emoji_u1f469_1f3fb_200d_1f9bd.svg', '6eb67dc05dc92b68e0673fc78b087259e41b72e2f6098394d75334c7b9b972e5'),
            ('noto_22.bin', '2D/svg/emoji_u1f469_1f3fb_200d_2764_200d_1f468_1f3fc.svg', 'e9d7caac6841ef800c23157942a9736d932fed212750b1181949f725cad27e79'),
            ('noto_23.bin', '2D/svg/emoji_u1f469_1f3fc_200d_1f33e.svg', 'b4927d3c350a18e15bc7987e2434e4f4d8d28d278423609f021ea7055e5db0e8'),
            ('noto_24.bin', '2D/svg/emoji_u1f469_1f3fc_200d_1f91d_200d_1f468_1f3ff.svg', '10ca58631dc1cbba4c816e55daf95a9b1aba812d06cd1b7c6685579f2c9f7fb2'),
            ('noto_25.bin', '2D/svg/emoji_u1f469_1f3fc_200d_1f9bc.svg', 'b70d7546f2ad299d2195d8626d979fee7bc214024d1d77eb7d3e2215a33d23bd'),
            ('noto_26.bin', '2D/svg/emoji_u1f469_1f3fd_200d_1faef_200d_1f469_1f3fe.svg', '7935e8e3da7c8ad737e9051e68a7dd6906a0a75860b3b4e459c9d871105c3b5c'),
            ('noto_27.bin', '2D/svg/emoji_u1f469_1f3ff_200d_1f91d_200d_1f469_1f3fe.svg', '13f77192f050ad147e150b80699a662407c867b3c1bbd37b853e2a220779c51a'),
            ('noto_28.bin', '2D/svg/emoji_u1f469_200d_1f9bc.svg', 'be30ca27663fd61eab53c3c15cc4fcd5d33cea51fade16ebbde80043c25dc893'),
            ('noto_29.bin', '2D/svg/emoji_u1f46e_1f3fb.svg', '61ee7ee2095106b6952eb877d3ba502b37815d0f5c61d2f8177c3e95bef8b5d9'),
            ('noto_30.bin', '2D/svg/emoji_u1f470.svg', '09ef1eb584dcf31b43b0f0bea159ac29bd3a9809c457f70db3ef2bcf8cb72c8f'),
            ('noto_31.bin', '2D/svg/emoji_u1f477_1f3fe_200d_2642.svg', 'd94ecfed60cb56d17f96d94322f7776f383a708f423306675e46095a86160f5b'),
            ('noto_32.bin', '2D/svg/emoji_u1f481_1f3fd_200d_2640.svg', '307587662475d2a475dca922d74609b042d6764c7167c976eb91ed482bd20e49'),
            ('noto_33.bin', '2D/svg/emoji_u1f4fc.svg', '3279ac52e8b137350940891d0ce97702b85e52b0e86e4e2339dcbc85542e49d5'),
            ('noto_34.bin', '2D/svg/emoji_u1f575_1f3fc_200d_2640.svg', 'be596cd7539a4862eb89073760a2bfbfe38df2180bb46f0f8318c9b293979a16'),
            ('noto_35.bin', '2D/svg/emoji_u1f575_1f3fd_200d_2640.svg', '67f9a4d2c7b0415129a342847d649e5322acd2260e6345f18050b742fd97af4a'),
            ('noto_36.bin', '2D/svg/emoji_u1f63c.svg', '77bb2403631f845a67b969229367fde6722caff59e8901dbd9a29e8ed5a407cc'),
            ('noto_37.bin', '2D/svg/emoji_u1f647_1f3ff_200d_2640.svg', 'd3628828dc87b5889588bd7a5509b295821369ec346721a19e81cd505a69d51c'),
            ('noto_38.bin', '2D/svg/emoji_u1f6b8.svg', '86ad409233f2b5bbc2c65d121c8d40d64319aebd6f995250fd6dfa59ed81a574'),
            ('noto_39.bin', '2D/svg/emoji_u1f6e4.svg', '59e683d559ae41260fba7a10a2784cb4a9fbd254ade3e8b91af72e7d522bf47c'),
            ('noto_40.bin', '2D/svg/emoji_u1f912.svg', '74277148e0837ba81e682de8615bdf4781586fcf49183b5970fd3f6b588b9223'),
            ('noto_41.bin', '2D/svg/emoji_u1f926.svg', 'dbeacd64d8622e645b98db7332836ec6cc105b922e262cee420b3a17113635ea'),
            ('noto_42.bin', '2D/svg/emoji_u1f926_1f3fc_200d_2642.svg', '5c1799c043bcb0d564bcfdde2b4f2bb8afe3b433db894fcf3c30d6095ffcf33d'),
            ('noto_43.bin', '2D/svg/emoji_u1f9ab.svg', 'd5a98d21743325e3ace59ced6071e7eaa14584c8fe8ccc512c3871edb858e62a'),
            ('noto_44.bin', '2D/svg/emoji_u1f9b9_1f3fb.svg', 'f8e22514eaf8ce1e45b46bbc4e92c61791cd7b8844641e0a13fde8e624045dec'),
            ('noto_45.bin', '2D/svg/emoji_u1f9cd_1f3fb.svg', '22dbdcb241d640f88dda913072c6d33145b00dd9182dc389473983b3ffd4ffc1'),
            ('noto_46.bin', '2D/svg/emoji_u1f9d1_1f3fb_200d_2764_200d_1f9d1_1f3fd.svg', '7aa58d3c4ce9984e9dba38082516a0e78e42f169e15fcd05af5db982bdb6be51'),
            ('noto_47.bin', '2D/svg/emoji_u1f9d1_1f3fc_200d_1faef_200d_1f9d1_1f3fe.svg', '8e6bb21261c4b997a1e104ea9f23d3e8f64ad50ed3310760251fbe61ffe0c34b'),
            ('noto_48.bin', '2D/svg/emoji_u1f9d1_1f3ff_200d_2764_200d_1f9d1_1f3fc.svg', 'cf40a013bdc956cf19fa2038a2eea59afcaa7c94d4ea5af385305366be05b070'),
            ('noto_49.bin', '2D/svg/emoji_u1f9d3_1f3fb.svg', '210bed72fe37b10ad9691ed2cc464cbef08a1d85a59cba53cd475107aa13de3d'),
            ('noto_50.bin', '2D/svg/emoji_u1f9dd_1f3fc_200d_2640.svg', 'db4f9ae7b1bdaa9076a704caa03396203fc1b6c5f79ddbb921e2696594c64fdf'),
        ],
    },
    'resvg-alpha-50': {
        "repo": 'linebender/resvg-test-suite',
        "commit": 'd8e064337faf01bc5a9579187a56dbdbe3eacc72',
        "size": (512, 512),
        "files": [
            ('resvg_01.bin', 'tests/paint-servers/linearGradient/hsla-color.svg', 'f55012a65a670a36b7431a5ebf7b86982aa984fc4ecaf167bfaf42569c4dda26'),
            ('resvg_02.bin', 'tests/paint-servers/linearGradient/single-stop-with-opacity-used-by-fill-and-stroke.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_03.bin', 'tests/paint-servers/linearGradient/single-stop-with-opacity-used-by-fill.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_04.bin', 'tests/paint-servers/radialGradient/hsla-color.svg', 'f55012a65a670a36b7431a5ebf7b86982aa984fc4ecaf167bfaf42569c4dda26'),
            ('resvg_05.bin', 'tests/painting/fill-opacity/50percent.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_06.bin', 'tests/painting/fill-opacity/half-opacity.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_07.bin', 'tests/painting/fill-opacity/nested.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_08.bin', 'tests/painting/fill-opacity/on-parent.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_09.bin', 'tests/painting/fill-opacity/with-linearGradient.svg', '96ffffc4d35f655927674834dc663514615f0c7920ed239054d692fe3df91d32'),
            ('resvg_10.bin', 'tests/painting/fill-opacity/with-opacity.svg', '3c175bce6ea3718a4d8607a506a4e63e0274a04743da916fd9080f3940c59849'),
            ('resvg_11.bin', 'tests/painting/fill-rule/evenodd.svg', 'd63b8ac50efaa8595ea499b5d71e40ae417182089ef5a139be946c1348190d37'),
            ('resvg_12.bin', 'tests/painting/fill/hsl-with-alpha.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_13.bin', 'tests/painting/fill/hsla-with-percentage-s-and-l-values.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_14.bin', 'tests/painting/fill/rgb-0-127-0-0.5.svg', '950ebc3612e9191f6e82625b44488e2fdb90bfaf738dd2fceb66d57eeaa6d6ac'),
            ('resvg_15.bin', 'tests/painting/fill/rgba-0-127-0-0.5.svg', '950ebc3612e9191f6e82625b44488e2fdb90bfaf738dd2fceb66d57eeaa6d6ac'),
            ('resvg_16.bin', 'tests/painting/fill/rgba-0-127-0-50percent.svg', '950ebc3612e9191f6e82625b44488e2fdb90bfaf738dd2fceb66d57eeaa6d6ac'),
            ('resvg_17.bin', 'tests/painting/fill/rgba-0-50percent-0-0.5.svg', '950ebc3612e9191f6e82625b44488e2fdb90bfaf738dd2fceb66d57eeaa6d6ac'),
            ('resvg_18.bin', 'tests/painting/fill/rgba-0percent-50percent-0percent-0.5.svg', '950ebc3612e9191f6e82625b44488e2fdb90bfaf738dd2fceb66d57eeaa6d6ac'),
            ('resvg_19.bin', 'tests/painting/mix-blend-mode/as-property.svg', '3b86f8eac7501832ce52baf66e046a883c9eaf45b841c5966716367aa99ebf70'),
            ('resvg_20.bin', 'tests/painting/mix-blend-mode/color-burn.svg', '3b86f8eac7501832ce52baf66e046a883c9eaf45b841c5966716367aa99ebf70'),
            ('resvg_21.bin', 'tests/painting/mix-blend-mode/color-dodge.svg', '3b86f8eac7501832ce52baf66e046a883c9eaf45b841c5966716367aa99ebf70'),
            ('resvg_22.bin', 'tests/painting/mix-blend-mode/color.svg', '3b86f8eac7501832ce52baf66e046a883c9eaf45b841c5966716367aa99ebf70'),
            ('resvg_23.bin', 'tests/painting/mix-blend-mode/opacity-on-element.svg', 'ae69f0b5722e4668b4f7c81627d7d3a4556b1a4cce901b58d5cd627ee84d4704'),
            ('resvg_24.bin', 'tests/painting/mix-blend-mode/opacity-on-group.svg', 'ae69f0b5722e4668b4f7c81627d7d3a4556b1a4cce901b58d5cd627ee84d4704'),
            ('resvg_25.bin', 'tests/painting/opacity/50percent.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_26.bin', 'tests/painting/opacity/clamp-value-2.svg', '9c986e1927635969a7eb30dce5d82113d9f6fdbc03eefad75637555445b4228b'),
            ('resvg_27.bin', 'tests/painting/opacity/group-opacity.svg', 'd331167db48480a1ff5fea256c2dcbf375a0428b805cf898f5c2995cb19240af'),
            ('resvg_28.bin', 'tests/painting/opacity/mixed-group-opacity.svg', '90ddd8676478ea1f11f35aebfaa9e1e9d0e61f945f421bdb9ba2f74b094fe849'),
            ('resvg_29.bin', 'tests/painting/opacity/on-the-root-svg.svg', '6229ab5ba2c08a6cf37cabf4754f4b6251306503ee28d18dbebda712fa68160b'),
            ('resvg_30.bin', 'tests/shapes/circle/simple-case.svg', 'd915a562702ef57e4a2161a6ee44322924197f4e19e80baff7c048d3b06853d8'),
            ('resvg_31.bin', 'tests/shapes/ellipse/simple-case.svg', '6b6831e01aadc11dc5b3c919aa9c47f8c48793fcf643c1cb2b45514597bb6a86'),
            ('resvg_32.bin', 'tests/shapes/path/M-L-Z-A.svg', '0a3a0ae7ab9a63171f2565556dab0c9e617bd8158c65b7453041c89476f4dee7'),
            ('resvg_33.bin', 'tests/shapes/path/M-L-Z-L-L.svg', '9ca373273c16362cffd20eec75608835e119ab1efdaf44ffccc17138df3e9ee7'),
            ('resvg_34.bin', 'tests/shapes/path/no-commawsp-after-sweep-flag.svg', '56e8b0c3ebb847cc66b60e6838729c75d7129d4af6b8c68e2f78336e535d00b5'),
            ('resvg_35.bin', 'tests/shapes/path/no-commawsp-between-and-after-arc-flags.svg', '7dc3a0bfdd03fb59656ee2075214f43bd21145d5c430746ef7fe58bda7a00746'),
            ('resvg_36.bin', 'tests/shapes/path/no-commawsp-between-arc-flags.svg', 'fd8054398b846fcbf32e8240d0aef0025ea3893915ce28fb9977ce4bfce9e247'),
            ('resvg_37.bin', 'tests/shapes/polygon/ignore-odd-points.svg', '8721b8f7dbd1fb7e9c823d0a87196fd2b57e58aa3943e5d5e5404a9a64ab1a54'),
            ('resvg_38.bin', 'tests/shapes/rect/rounded-rect.svg', '3b85e5b2285fb5aa6e9ae4625dc9b690b20e1a7e7c895f25b67c520e8629e17c'),
            ('resvg_39.bin', 'tests/shapes/rect/rx-and-ry-attributes-clamping-order.svg', '7ee8c0a4958f1958814b92d50d90bf8ce5589afe2ac9958ead16110c86c870cb'),
            ('resvg_40.bin', 'tests/shapes/rect/rx-attribute-resolving.svg', '4f7dcdeb8d3aada9a37670b8b1243411d52697b14af9025f6efb47dafca7da70'),
            ('resvg_41.bin', 'tests/shapes/rect/ry-attribute-resolving.svg', '4f7dcdeb8d3aada9a37670b8b1243411d52697b14af9025f6efb47dafca7da70'),
            ('resvg_42.bin', 'tests/structure/transform/default.svg', '87c86df59b0eb77d43d160d9478488af3fba310e5059c149e736ab83ed2375d8'),
            ('resvg_43.bin', 'tests/structure/transform/direct-transform.svg', 'bf5ce717e997c8f2cc7f9e37309a1bf8805b004c27bfc6375975f5510bab5324'),
            ('resvg_44.bin', 'tests/structure/transform/extra-spaces.svg', '1c75a0909c38bf4880381682ca830850e2eddaab04a61ee52acb7a1536dc95ef'),
            ('resvg_45.bin', 'tests/structure/transform/matrix-no-commas.svg', '1c75a0909c38bf4880381682ca830850e2eddaab04a61ee52acb7a1536dc95ef'),
            ('resvg_46.bin', 'tests/structure/use/complex-style-resolving-order.svg', 'ce6bfa2b99551a54a9c5904e73e5f1193a2250ab9b1d7d978dd540d798d9226a'),
            ('resvg_47.bin', 'tests/structure/use/href-without-the-xlink-namespace.svg', '35da7f74565ac3775648b555c3646bb21433a63047533f4a2f86535448934f9f'),
            ('resvg_48.bin', 'tests/structure/use/indirect.svg', '3fcf536b28f1f6bcdfd16ae86cb53966502c1cd092638039fc8cbc93b756ae48'),
            ('resvg_49.bin', 'tests/structure/use/non-linear-order.svg', '9e80583adf8a29ad4d6926eb33fa5f7878fb915ad6524b41af268026cb95d6d1'),
            ('resvg_50.bin', 'tests/structure/use/xlink-to-svg-element-with-x-y-on-use.svg', 'd3d3cf1187e9776e732a2bb2859a591b4849a3e856ba03e538dbf58c188cac40'),
        ],
    },
    'vgcpu-dense': {
        "repo": 'mfabbri77/VGCPU-Benchmark',
        "commit": '76e7f6d69338f9b1df92cf3736c536f49b21d7d8',
        "size": (1024, 1024),
        "files": [
            ('vgcpu_01.bin', 'assets/svg/boston.svg', '9de9344b04bc26f27557d389be9a6d5752d7f3aa23c5bb5b9cbee9dab53e1a1b'),
            ('vgcpu_02.bin', 'assets/svg/car.svg', '8d811889b923ec491db208ddf274e16430783bc4a93f7230f71a6ffd19e0585e'),
            ('vgcpu_03.bin', 'assets/svg/hawaii.svg', '4650f06210496d5be2feee3c34b74288bfe34995e24100afa6690049f581b3e6'),
            ('vgcpu_04.bin', 'assets/svg/paris.svg', '9ba9cc5be060ccf1fd024b55c93abff3398f13e6332f12ad9ca842ac26fac9e3'),
        ],
    },
}

def _load_svg_converter():
    path = Path(__file__).with_name("svg_to_r2d1.py")
    spec = importlib.util.spec_from_file_location("raster2d_svg_to_r2d1", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _manifest_digest(files: list[str], sha256s: dict[str, str]) -> str:
    payload = "".join(f"{sha256s[f]}  {f}\n" for f in files)
    return sha256(payload.encode("ascii")).hexdigest()


def _fetch_url(url: str) -> bytes:
    last_err = None
    for attempt in range(5):
        req = Request(url, headers={"User-Agent": "lang-speed-bench/1.0"})
        try:
            with urlopen(req, timeout=120) as response:
                return response.read()
        except Exception as err:
            last_err = err
            time.sleep(0.5 * (attempt + 1))
    raise RuntimeError(f"failed to fetch {url}: {last_err}") from last_err


def commands(d):
    """Convert this SVG's relative commands to absolute line/cubic control points."""
    tokens = re.findall(r"[a-zA-Z]|[-+]?(?:\d+\.?\d*|\.\d+)", d)
    point = (Decimal(0), Decimal(0))
    control = None
    i = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            op = tokens[i]
            i += 1
        if op == "z":
            if i != len(tokens):
                raise ValueError("unexpected subpath")
            if point != start:
                yield [start]
            return
        width = {"m": 2, "M": 2, "l": 2, "L": 2, "v": 1, "s": 4, "c": 6}[op]
        values = list(map(Decimal, tokens[i:i + width]))
        i += width
        if op == "v":
            values.insert(0, Decimal(0))
        pts = list(zip(values[::2], values[1::2]))
        x, y = point
        if op.islower():
            pts = [(x + a, y + b) for a, b in pts]
        if op in ("m", "M"):
            start = pts[0]
            op = "l" if op == "m" else "L"
        elif op == "s":
            pts.insert(0, (2 * x - control[0], 2 * y - control[1]) if control else point)
        point = pts[-1]
        control = pts[1] if len(pts) == 3 else None
        yield pts
    raise ValueError("expected a closed fill path")


def encode(w, h, paths):
    buf = bytearray(struct.pack("<4sHHI", b"R2D1", w, h, len(paths)))
    for rgba, start, segments in paths:
        if segments and segments[-1][-1] != start:
            raise ValueError("expected a closed path")
        buf.extend(struct.pack("<4sIHH", rgba, len(segments), *start))
        for pts in segments:
            buf.append(len(pts))
            for point in pts:
                if not (0 <= point[0] <= w * 16 and 0 <= point[1] <= h * 16):
                    raise ValueError("control point outside canvas")
                buf.extend(struct.pack("<HH", *point))
    return bytes(buf)


def convert(data):
    if sha256(data).hexdigest() != SOURCE:
        raise ValueError("unexpected Ghostscript Tiger source")
    scene = ET.fromstring(data)[0]
    a, b, c, d, e, f = map(Decimal, scene.attrib["transform"][7:-1].split(","))

    def project(pair):
        x, y = pair
        scale = Decimal(16 * SIZE) / 900
        return (round((a * x + c * y + e) * scale) + 512,
                round((b * x + d * y + f) * scale) + 512)

    paths = []
    for group in scene:
        if "fill" not in group.attrib:
            continue
        rgb = group.attrib["fill"][1:]
        if len(rgb) == 3:
            rgb = "".join(x * 2 for x in rgb)
        color = bytes.fromhex(rgb + "ff")
        path = commands(group[0].attrib["d"])
        start = project(next(path)[0])
        segments = [[project(p) for p in cmd] for cmd in path]
        paths.append((color, start, segments))
    if len(paths) != 227:
        raise ValueError("unexpected number of closed fills")
    return encode(SIZE + 64, SIZE + 64, paths)


def small_scene():
    return encode(32, 32, [
        (bytes((240, 20, 0, 150)), (32, 32),
         [[(480, 32)], [(480, 480)], [(32, 480)], [(32, 32)]]),
        (bytes((10, 120, 230, 200)), (0, 256),
         [[(128, 0), (384, 0), (512, 256)], [(128, 512), (384, 512), (0, 256)]]),
        (bytes((30, 220, 65, 255)), (130, 2),
         [[(386, 510)], [(130, 510)], [(386, 2)], [(130, 2)]])
    ])


def prepare(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    # 1. Existing Ghostscript Tiger and synthetic cross fixture.
    tiger_bin = root / "tiger.bin"
    cross_bin = root / "cross.bin"
    have_base = (
        tiger_bin.exists() and sha256(tiger_bin.read_bytes()).hexdigest() == INPUTS["tiger"]
        and cross_bin.exists() and sha256(cross_bin.read_bytes()).hexdigest() == INPUTS["cross"]
    )
    if not have_base:
        source = root / "Ghostscript_Tiger.svg"
        if source.exists():
            data = source.read_bytes()
        else:
            data = _fetch_url(URL)
        for name, scene in (("tiger", convert(data)), ("cross", small_scene())):
            if sha256(scene).hexdigest() != INPUTS[name]:
                raise ValueError("unexpected raster fixture: " + name)
            (root / (name + ".bin")).write_bytes(scene)
        if not source.exists():
            source.write_bytes(data)

    # 2. Multi-corpus SVG suites (reuse verified .bin files offline if already present).
    converter = None
    for corpus, spec in CORPORA.items():
        w, h = spec["size"]
        repo = spec["repo"]
        commit = spec["commit"]
        for fname, upath, expected_sha in spec["files"]:
            dst = root / fname
            if dst.exists():
                if sha256(dst.read_bytes()).hexdigest() == expected_sha:
                    continue
            if converter is None:
                converter = _load_svg_converter()
            local_svg = root / "sources" / corpus / upath
            if local_svg.exists():
                svg_bytes = local_svg.read_bytes()
            else:
                url = f"https://raw.githubusercontent.com/{repo}/{commit}/{quote(upath)}"
                svg_bytes = _fetch_url(url)
            blob, _ = converter.svg_to_r2d1(svg_bytes, w, h)
            got = sha256(blob).hexdigest()
            if got != expected_sha:
                raise ValueError(f"unexpected raster fixture {fname}: {got} != {expected_sha}")
            dst.write_bytes(blob)


def cases(root: Path) -> list[dict]:
    result = [
        dict(name="raster2d/" + name, mode="fill", file=name + ".bin",
             sha256=digest, cores=1, hot=HOT, timed=name == "tiger")
        for name, digest in INPUTS.items()
    ]
    for corpus, spec in CORPORA.items():
        files = [fname for fname, _, _ in spec["files"]]
        sha256s = {fname: digest for fname, _, digest in spec["files"]}
        result.append(dict(
            name="raster2d/" + corpus,
            mode="fill",
            files=files,
            sha256s=sha256s,
            sha256=_manifest_digest(files, sha256s),
            cores=1,
            hot=HOT,
            timed=True,
        ))
    return result


def flatten(start, segments):
    """Integer Bernstein polynomials, independent of the FP32 de Casteljau kernel."""
    yield start
    for points in segments:
        if len(points) == 3:
            for t in range(1, 8):
                s = 8 - t
                weights = (s ** 3, 3 * s * s * t, 3 * s * t * t, t ** 3)
                yield tuple((sum(w * x for w, x in zip(weights, cols)) + 256) // 512
                            for cols in zip(start, *points))
        start = points[-1]
        yield start


def sample_rows(vertices):
    """Intersect each edge with all sample rows directly; no buckets or active list."""
    rows = defaultdict(list)
    a = next(vertices)
    for b in vertices:
        (x0, y0), (x1, y1) = sorted((a, b), key=lambda p: p[1])
        sign = 1 if a[1] < b[1] else -1
        for y in range(y0 // 4, y1 // 4 + 1):
            sy = y * 4 + 2
            if y0 <= sy < y1:
                dy = y1 - y0
                num = (y1 - sy) * x0 + (sy - y0) * x1
                rows[y].append(((num // dy + 2) // 4, sign))
        a = b
    return rows


def reference(raw):
    """Untiled scanlines, sparse per-pixel sample counts and direct source-over."""
    pos = 0

    def read(fmt):
        nonlocal pos
        fmt = "<" + fmt
        values = struct.unpack_from(fmt, raw, pos)
        pos += struct.calcsize(fmt)
        return values

    magic, w, h, count = read("4sHHI")
    if magic != b"R2D1":
        raise ValueError("bad raster header")
    frame = bytearray(w * h * 4)
    for _ in range(count):
        color, n, x, y = read("4sIHH")
        segments = [[read("HH") for _ in range(read("B")[0])] for _ in range(n)]
        rows = sample_rows(flatten((x, y), segments))
        for py in {sy // 4 for sy in rows}:
            samples = defaultdict(int)
            for sy in range(4 * py, 4 * py + 4):
                winding = 0
                prev = 0
                for end, sign in sorted(rows.get(sy, ())):
                    if winding:
                        for sx in range(prev, end):
                            samples[sx // 4] += 1
                    winding += sign
                    prev = end
                if winding:
                    raise ValueError("open fill")
            for px, hits in samples.items():
                alpha = (color[3] * hits + 8) // 16
                for channel, source in enumerate((*color[:3], 255)):
                    i = 4 * (py * w + px) + channel
                    frame[i] = (frame[i] * (255 - alpha) + source * alpha + 127) // 255
    if pos != len(raw):
        raise ValueError("trailing raster data")
    return bytes(frame)


def oracle(root: Path, case: dict) -> bytes:
    if "files" in case:
        digests = case["sha256s"]
        if _manifest_digest(case["files"], digests) != case["sha256"]:
            raise ValueError("raster manifest digest mismatch")
        frames = bytearray()
        for fname in case["files"]:
            raw = (root / fname).read_bytes()
            if sha256(raw).hexdigest() != digests[fname]:
                raise ValueError(f"raster input digest mismatch: {fname}")
            frames.extend(reference(raw))
        return bytes(frames)
    raw = (root / case["file"]).read_bytes()
    if sha256(raw).hexdigest() != INPUTS[Path(case["file"]).stem]:
        raise ValueError("raster input digest mismatch")
    return reference(raw)
