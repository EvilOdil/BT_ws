import sys
if sys.prefix == '/home/odilj/miniconda3':
    sys.real_prefix = sys.prefix
    sys.prefix = sys.exec_prefix = '/home/odilj/Documents/BT_ws/install/robot_bt'
