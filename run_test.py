#!/usr/bin/env python3
"""
综合测试脚本
启动资源波动测试，并用监控工具监控，最后验证结果
"""

import subprocess
import time
import os
import sys
import csv


def run_test():
    """运行综合测试"""
    print("=" * 70)
    print("进程监控工具综合测试")
    print("=" * 70)
    
    # 测试参数
    test_duration = 25  # 总测试时间（秒）
    sample_interval = 1  # 采样间隔（秒）
    cpu_cycle = 6  # CPU波动周期（秒）
    
    print(f"\n测试配置:")
    print(f"  - 总测试时间: {test_duration} 秒")
    print(f"  - 采样间隔: {sample_interval} 秒")
    print(f"  - CPU波动周期: {cpu_cycle} 秒 (高CPU {cpu_cycle//2}秒 + 低CPU {cpu_cycle//2}秒)")
    print(f"  - 预期采样点数: 约 {test_duration // sample_interval} 个")
    print()
    
    # 清理旧的输出文件
    old_files = [
        'test_monitor.csv', 
        'test_monitor_overview.png', 
        'test_monitor_cpu_flame.png',
        'test_monitor_timeseries.png',
        'test_monitor_sampling.png'
    ]
    for f in old_files:
        if os.path.exists(f):
            os.remove(f)
            print(f"已清理旧文件: {f}")
    
    # ========== 步骤1: 启动资源波动测试脚本 ==========
    print("\n" + "-" * 70)
    print("步骤1: 启动资源波动测试脚本")
    print("-" * 70)
    
    spiker_cmd = [
        sys.executable, 'resource_spiker.py',
        '-c', str(cpu_cycle),
        '-d', str(test_duration + 10)  # 多运行10秒，确保监控完成
    ]
    
    print(f"执行命令: {' '.join(spiker_cmd)}")
    
    spiker_proc = subprocess.Popen(
        spiker_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    
    spiker_pid = spiker_proc.pid
    print(f"资源波动测试脚本已启动，PID: {spiker_pid}")
    
    # 等待2秒让测试脚本完全启动
    time.sleep(2)
    
    # ========== 步骤2: 启动监控工具 ==========
    print("\n" + "-" * 70)
    print("步骤2: 启动监控工具，监控测试脚本 (PID: {})".format(spiker_pid))
    print("-" * 70)
    
    monitor_cmd = [
        sys.executable, 'process_monitor.py',
        '-p', str(spiker_pid),
        '-i', str(sample_interval),
        '-d', str(test_duration),
        '-o', 'test_monitor'
    ]
    
    print(f"执行命令: {' '.join(monitor_cmd)}")
    print("\n监控进行中，请稍候...")
    
    monitor_proc = subprocess.Popen(
        monitor_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    
    # 等待监控完成
    monitor_stdout, monitor_stderr = monitor_proc.communicate(timeout=test_duration + 30)
    
    print("\n" + "-" * 70)
    print("监控工具输出:")
    print("-" * 70)
    print(monitor_stdout)
    if monitor_stderr:
        print("\n错误输出:")
        print(monitor_stderr)
    
    # 等待测试脚本完成或终止它
    print("\n" + "-" * 70)
    print("停止资源波动测试脚本")
    print("-" * 70)
    
    try:
        spiker_proc.terminate()
        spiker_proc.wait(timeout=5)
        print("测试脚本已正常终止")
    except subprocess.TimeoutExpired:
        spiker_proc.kill()
        print("测试脚本已被强制终止")
    
    spiker_stdout, spiker_stderr = spiker_proc.communicate()
    print("\n测试脚本输出:")
    print(spiker_stdout)
    if spiker_stderr:
        print("\n测试脚本错误:")
        print(spiker_stderr)
    
    # ========== 步骤3: 验证结果 ==========
    print("\n" + "=" * 70)
    print("步骤3: 验证监控结果")
    print("=" * 70)
    
    # 检查CSV文件是否存在
    csv_file = 'test_monitor.csv'
    if not os.path.exists(csv_file):
        print(f"错误: CSV文件 {csv_file} 不存在")
        return False
    
    print(f"\n✓ CSV文件已生成: {os.path.abspath(csv_file)}")
    
    # 读取CSV并分析
    print("\n" + "-" * 70)
    print("CSV数据分析:")
    print("-" * 70)
    
    with open(csv_file, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    
    print(f"总采样点数: {len(rows)}")
    
    # 提取各指标
    cpu_values = [float(r['cpu_percent']) for r in rows]
    rss_values = [float(r['memory_rss_mb']) for r in rows]
    thread_values = [int(r['threads']) for r in rows]
    fd_values = [int(r['fds']) for r in rows]
    
    # 计算统计
    def calc_stats(values, name, unit=''):
        v_min = min(values)
        v_max = max(values)
        v_avg = sum(values) / len(values)
        fluctuation = v_max - v_min
        
        print(f"\n【{name}】")
        print(f"  最小值: {v_min:.2f}{unit}")
        print(f"  最大值: {v_max:.2f}{unit}")
        print(f"  平均值: {v_avg:.2f}{unit}")
        print(f"  波动幅度: {fluctuation:.2f}{unit}")
        
        return v_min, v_max, v_avg, fluctuation
    
    cpu_min, cpu_max, cpu_avg, cpu_fluc = calc_stats(cpu_values, "CPU使用率", "%")
    rss_min, rss_max, rss_avg, rss_fluc = calc_stats(rss_values, "内存RSS", " MB")
    thread_min, thread_max, thread_avg, thread_fluc = calc_stats(thread_values, "线程数")
    fd_min, fd_max, fd_avg, fd_fluc = calc_stats(fd_values, "文件描述符数")
    
    # 验证波动是否存在
    print("\n" + "-" * 70)
    print("波动验证:")
    print("-" * 70)
    
    tests_passed = 0
    tests_total = 0
    
    # CPU波动验证
    tests_total += 1
    if cpu_fluc > 10:  # CPU波动超过10%
        print(f"✓ CPU波动验证通过: 波动幅度 {cpu_fluc:.1f}% > 10%")
        tests_passed += 1
    else:
        print(f"✗ CPU波动验证失败: 波动幅度 {cpu_fluc:.1f}% <= 10%")
        # 检查是否有高CPU时段
        high_cpu_count = sum(1 for v in cpu_values if v > 30)
        if high_cpu_count > 0:
            print(f"  注意: 有 {high_cpu_count} 个采样点CPU使用率 > 30%")
    
    # 内存波动验证
    tests_total += 1
    if rss_fluc > 10:  # 内存波动超过10MB
        print(f"✓ 内存波动验证通过: 波动幅度 {rss_fluc:.1f} MB > 10 MB")
        tests_passed += 1
    else:
        print(f"✗ 内存波动验证失败: 波动幅度 {rss_fluc:.1f} MB <= 10 MB")
        # 检查是否有内存分配
        high_mem_count = sum(1 for v in rss_values if v > 50)
        if high_mem_count > 0:
            print(f"  注意: 有 {high_mem_count} 个采样点内存 > 50 MB")
    
    # 线程波动验证
    tests_total += 1
    if thread_fluc >= 5:  # 线程数波动超过5
        print(f"✓ 线程数波动验证通过: 波动幅度 {thread_fluc} >= 5")
        tests_passed += 1
    else:
        print(f"✗ 线程数波动验证失败: 波动幅度 {thread_fluc} < 5")
    
    # 文件描述符波动验证
    tests_total += 1
    if fd_fluc >= 5:  # FD波动超过5
        print(f"✓ 文件描述符波动验证通过: 波动幅度 {fd_fluc} >= 5")
        tests_passed += 1
    else:
        print(f"✗ 文件描述符波动验证失败: 波动幅度 {fd_fluc} < 5")
    
    # 检查图表文件
    print("\n" + "-" * 70)
    print("图表文件检查:")
    print("-" * 70)
    
    chart_files = [
        ('test_monitor_timeseries.png', '时间序列图表（时间轴）'),
        ('test_monitor_sampling.png', '采样点分析图表（采样序号轴）')
    ]
    
    for chart_file, chart_name in chart_files:
        tests_total += 1
        if os.path.exists(chart_file):
            file_size = os.path.getsize(chart_file)
            if file_size > 1000:  # 大于1KB
                print(f"✓ {chart_name}已生成: {os.path.abspath(chart_file)} ({file_size} 字节)")
                tests_passed += 1
            else:
                print(f"✗ {chart_name}文件太小: {file_size} 字节")
        else:
            print(f"✗ {chart_name}不存在: {chart_file}")
    
    # 最终结果
    print("\n" + "=" * 70)
    print("测试总结")
    print("=" * 70)
    print(f"通过测试: {tests_passed}/{tests_total}")
    
    if tests_passed == tests_total:
        print("\n✓ 所有测试通过！监控工具工作正常。")
        return True
    else:
        print(f"\n⚠ 部分测试未通过 ({tests_total - tests_passed} 项)")
        print("可能的原因:")
        print("  - 测试时间太短，波动周期未完整展现")
        print("  - 系统资源限制")
        return False


if __name__ == '__main__':
    success = run_test()
    sys.exit(0 if success else 1)
