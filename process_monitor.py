#!/usr/bin/env python3
"""
进程资源监控工具
用于持续记录进程的CPU、内存、线程数和文件描述符变化
"""

import argparse
import csv
import os
import time
import signal
import sys
from datetime import datetime
from typing import List, Dict, Optional, Any

try:
    import psutil
except ImportError:
    print("错误: 缺少 psutil 库，请运行: pip install psutil")
    sys.exit(1)

try:
    import matplotlib
    matplotlib.use('Agg')  # 非交互式后端
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False
    print("警告: 缺少 matplotlib 库，图表功能将不可用。运行: pip install matplotlib")


class ProcessMonitor:
    """进程监控类"""
    
    def __init__(self, target: str, interval: float = 1.0, duration: Optional[float] = None,
                 output_prefix: str = "process_monitor"):
        """
        初始化监控器
        
        Args:
            target: 进程名或PID字符串
            interval: 采样间隔（秒）
            duration: 监控持续时间（秒），None表示持续直到手动停止
            output_prefix: 输出文件前缀
        """
        self.target = target
        self.interval = interval
        self.duration = duration
        self.output_prefix = output_prefix
        
        self.pid: Optional[int] = None
        self.process: Optional[psutil.Process] = None
        self.samples: List[Dict[str, Any]] = []
        self.running = False
        self.start_time: Optional[float] = None
        
    def find_process(self) -> bool:
        """根据目标找到进程"""
        try:
            # 尝试作为PID解析
            self.pid = int(self.target)
            if psutil.pid_exists(self.pid):
                self.process = psutil.Process(self.pid)
                return True
            else:
                print(f"错误: PID {self.pid} 不存在")
                return False
        except ValueError:
            # 作为进程名查找
            matching_processes = []
            for proc in psutil.process_iter(['pid', 'name']):
                try:
                    if self.target.lower() in proc.info['name'].lower():
                        matching_processes.append(proc)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            
            if len(matching_processes) == 0:
                print(f"错误: 没有找到匹配进程名 '{self.target}' 的进程")
                return False
            elif len(matching_processes) == 1:
                self.process = matching_processes[0]
                self.pid = self.process.pid
                print(f"找到进程: {self.process.info['name']} (PID: {self.pid})")
                return True
            else:
                print(f"找到多个匹配进程:")
                for proc in matching_processes:
                    try:
                        print(f"  - PID: {proc.pid}, 名称: {proc.info['name']}")
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                print("请使用精确的PID来监控")
                return False
    
    def sample(self) -> Optional[Dict[str, Any]]:
        """采集一次进程数据"""
        if not self.process:
            return None
        
        try:
            # 检查进程是否还在运行
            if not self.process.is_running():
                print(f"\n进程 {self.pid} 已停止运行")
                return None
            
            # 获取CPU百分比（需要调用两次才能得到准确值）
            cpu_percent = self.process.cpu_percent(interval=0.1)
            
            # 获取内存信息
            mem_info = self.process.memory_info()
            
            # 获取线程数
            try:
                num_threads = self.process.num_threads()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                num_threads = 0
            
            # 获取文件描述符数
            try:
                if hasattr(self.process, 'num_fds'):
                    num_fds = self.process.num_fds()
                else:
                    # Windows系统
                    num_fds = self.process.num_handles() if hasattr(self.process, 'num_handles') else 0
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                num_fds = 0
            
            sample = {
                'timestamp': time.time(),
                'datetime': datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
                'cpu_percent': cpu_percent,
                'memory_rss_bytes': mem_info.rss,
                'memory_rss_mb': mem_info.rss / (1024 * 1024),
                'threads': num_threads,
                'fds': num_fds
            }
            
            return sample
            
        except psutil.NoSuchProcess:
            print(f"\n进程 {self.pid} 已终止")
            return None
        except psutil.AccessDenied:
            print(f"\n无权限访问进程 {self.pid}")
            return None
        except Exception as e:
            print(f"\n采样错误: {e}")
            return None
    
    def signal_handler(self, signum, frame):
        """处理中断信号"""
        print("\n收到停止信号，正在停止监控...")
        self.running = False
    
    def start(self):
        """开始监控"""
        # 设置信号处理
        signal.signal(signal.SIGINT, self.signal_handler)
        signal.signal(signal.SIGTERM, self.signal_handler)
        
        # 查找进程
        if not self.find_process():
            return False
        
        # 初始化第一次CPU调用
        try:
            self.process.cpu_percent(interval=0)
        except Exception:
            pass
        
        print(f"\n开始监控进程 {self.pid}")
        print(f"采样间隔: {self.interval}秒")
        if self.duration:
            print(f"持续时间: {self.duration}秒")
        else:
            print("持续运行，按 Ctrl+C 停止")
        print("-" * 60)
        
        self.running = True
        self.start_time = time.time()
        sample_count = 0
        
        try:
            while self.running:
                # 检查是否超过持续时间
                if self.duration and (time.time() - self.start_time) >= self.duration:
                    print("\n达到监控持续时间，停止监控")
                    break
                
                # 采样
                sample = self.sample()
                if sample:
                    self.samples.append(sample)
                    sample_count += 1
                    
                    # 实时显示简单状态
                    status_line = (f"\r[{sample['datetime']}] "
                                  f"CPU: {sample['cpu_percent']:5.1f}% | "
                                  f"RSS: {sample['memory_rss_mb']:8.2f}MB | "
                                  f"Threads: {sample['threads']:4d} | "
                                  f"FDs: {sample['fds']:4d}")
                    print(status_line, end="", flush=True)
                else:
                    # 进程不存在或无法访问
                    break
                
                # 等待下一次采样
                time.sleep(max(0, self.interval - 0.1))  # 减去采样本身的时间
                
        except Exception as e:
            print(f"\n监控错误: {e}")
        finally:
            self.running = False
            print(f"\n\n监控结束，共采集 {len(self.samples)} 个样本")
            return True
    
    def calculate_statistics(self) -> Dict[str, Dict[str, float]]:
        """计算统计摘要"""
        if not self.samples:
            return {}
        
        # 提取各指标数据
        cpu_values = [s['cpu_percent'] for s in self.samples]
        rss_values = [s['memory_rss_mb'] for s in self.samples]
        thread_values = [s['threads'] for s in self.samples]
        fd_values = [s['fds'] for s in self.samples]
        
        def stats(values: List[float]) -> Dict[str, float]:
            """计算单个指标的统计数据"""
            if not values:
                return {}
            
            v_min = min(values)
            v_max = max(values)
            v_avg = sum(values) / len(values)
            v_fluctuation = v_max - v_min  # 波动幅度
            
            return {
                'min': round(v_min, 2),
                'max': round(v_max, 2),
                'avg': round(v_avg, 2),
                'fluctuation': round(v_fluctuation, 2)
            }
        
        return {
            'cpu_percent': stats(cpu_values),
            'memory_rss_mb': stats(rss_values),
            'threads': stats(thread_values),
            'fds': stats(fd_values)
        }
    
    def save_csv(self) -> str:
        """保存数据到CSV文件"""
        if not self.samples:
            print("没有数据可保存")
            return ""
        
        csv_path = f"{self.output_prefix}.csv"
        
        # 定义CSV字段
        fieldnames = ['timestamp', 'datetime', 'cpu_percent', 'memory_rss_bytes', 
                      'memory_rss_mb', 'threads', 'fds']
        
        try:
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for sample in self.samples:
                    writer.writerow({k: sample[k] for k in fieldnames})
            
            print(f"数据已保存到: {os.path.abspath(csv_path)}")
            return csv_path
        except Exception as e:
            print(f"保存CSV失败: {e}")
            return ""
    
    def generate_charts(self) -> List[str]:
        """生成分析图表"""
        if not MATPLOTLIB_AVAILABLE:
            print("matplotlib 不可用，跳过图表生成")
            return []
        
        if not self.samples:
            print("没有数据可生成图表")
            return []
        
        generated_charts = []
        
        # 准备数据
        timestamps = [datetime.fromtimestamp(s['timestamp']) for s in self.samples]
        cpu_values = [s['cpu_percent'] for s in self.samples]
        rss_values = [s['memory_rss_mb'] for s in self.samples]
        thread_values = [s['threads'] for s in self.samples]
        fd_values = [s['fds'] for s in self.samples]
        
        # 创建子图布局
        fig, axes = plt.subplots(4, 1, figsize=(12, 16))
        fig.suptitle(f'进程监控报告 (PID: {self.pid})', fontsize=14, fontweight='bold')
        
        # 1. CPU使用率图
        ax1 = axes[0]
        ax1.plot(timestamps, cpu_values, 'b-', linewidth=1, label='CPU %')
        ax1.fill_between(timestamps, cpu_values, alpha=0.3, color='blue')
        ax1.set_ylabel('CPU 使用率 (%)')
        ax1.set_title('CPU 使用率趋势')
        ax1.grid(True, alpha=0.3)
        ax1.legend(loc='upper right')
        ax1.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 2. 内存RSS图
        ax2 = axes[1]
        ax2.plot(timestamps, rss_values, 'g-', linewidth=1, label='RSS (MB)')
        ax2.fill_between(timestamps, rss_values, alpha=0.3, color='green')
        ax2.set_ylabel('内存 RSS (MB)')
        ax2.set_title('内存使用趋势')
        ax2.grid(True, alpha=0.3)
        ax2.legend(loc='upper right')
        ax2.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 3. 线程数图
        ax3 = axes[2]
        ax3.plot(timestamps, thread_values, 'r-', linewidth=1, label='线程数')
        ax3.fill_between(timestamps, thread_values, alpha=0.3, color='red')
        ax3.set_ylabel('线程数量')
        ax3.set_title('线程数变化趋势')
        ax3.grid(True, alpha=0.3)
        ax3.legend(loc='upper right')
        ax3.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 4. 文件描述符数图
        ax4 = axes[3]
        ax4.plot(timestamps, fd_values, 'purple', linewidth=1, label='FD数')
        ax4.fill_between(timestamps, fd_values, alpha=0.3, color='purple')
        ax4.set_ylabel('文件描述符数')
        ax4.set_title('文件描述符变化趋势')
        ax4.set_xlabel('时间')
        ax4.grid(True, alpha=0.3)
        ax4.legend(loc='upper right')
        ax4.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 自动调整日期标签
        fig.autofmt_xdate()
        plt.tight_layout(rect=[0, 0, 1, 0.96])
        
        # 保存主图表
        main_chart = f"{self.output_prefix}_overview.png"
        plt.savefig(main_chart, dpi=100, bbox_inches='tight')
        generated_charts.append(main_chart)
        print(f"总览图表已保存到: {os.path.abspath(main_chart)}")
        plt.close(fig)
        
        # 生成火焰图样式的CPU使用率图
        self._generate_cpu_flamechart(timestamps, cpu_values)
        flame_chart = f"{self.output_prefix}_cpu_flame.png"
        generated_charts.append(flame_chart)
        
        return generated_charts
    
    def _generate_cpu_flamechart(self, timestamps, cpu_values):
        """生成类似火焰图的CPU使用图"""
        if not MATPLOTLIB_AVAILABLE:
            return
        
        fig, ax = plt.subplots(figsize=(14, 6))
        
        # 创建颜色映射：CPU越高颜色越红
        norm = plt.Normalize(min(cpu_values), max(cpu_values))
        colors = plt.cm.Reds(norm(cpu_values))
        
        # 绘制条形图（类似火焰图效果）
        bars = ax.bar(range(len(timestamps)), cpu_values, color=colors, edgecolor='none')
        
        ax.set_xlabel('采样点')
        ax.set_ylabel('CPU 使用率 (%)')
        ax.set_title(f'CPU 使用率火焰图 (PID: {self.pid})')
        ax.grid(True, alpha=0.3, axis='y')
        
        # 添加颜色条
        sm = plt.cm.ScalarMappable(cmap='Reds', norm=norm)
        sm.set_array([])
        cbar = fig.colorbar(sm, ax=ax)
        cbar.set_label('CPU 使用率 (%)')
        
        plt.tight_layout()
        plt.savefig(f"{self.output_prefix}_cpu_flame.png", dpi=100, bbox_inches='tight')
        print(f"CPU火焰图已保存到: {os.path.abspath(f'{self.output_prefix}_cpu_flame.png')}")
        plt.close(fig)
    
    def print_summary(self):
        """打印统计摘要"""
        stats = self.calculate_statistics()
        if not stats:
            print("没有数据可生成摘要")
            return
        
        print("\n" + "=" * 60)
        print("监控统计摘要")
        print("=" * 60)
        
        print("\n【CPU 使用率】")
        cpu = stats['cpu_percent']
        print(f"  最小值: {cpu['min']:>6.2f}%")
        print(f"  最大值: {cpu['max']:>6.2f}%")
        print(f"  平均值: {cpu['avg']:>6.2f}%")
        print(f"  波动幅度: {cpu['fluctuation']:>6.2f}%")
        
        print("\n【内存 RSS】")
        mem = stats['memory_rss_mb']
        print(f"  最小值: {mem['min']:>8.2f} MB")
        print(f"  最大值: {mem['max']:>8.2f} MB")
        print(f"  平均值: {mem['avg']:>8.2f} MB")
        print(f"  波动幅度: {mem['fluctuation']:>8.2f} MB")
        
        print("\n【线程数】")
        threads = stats['threads']
        print(f"  最小值: {int(threads['min']):>6d}")
        print(f"  最大值: {int(threads['max']):>6d}")
        print(f"  平均值: {threads['avg']:>6.2f}")
        print(f"  波动幅度: {int(threads['fluctuation']):>6d}")
        
        print("\n【文件描述符数】")
        fds = stats['fds']
        print(f"  最小值: {int(fds['min']):>6d}")
        print(f"  最大值: {int(fds['max']):>6d}")
        print(f"  平均值: {fds['avg']:>6.2f}")
        print(f"  波动幅度: {int(fds['fluctuation']):>6d}")
        
        print("\n" + "=" * 60)


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='进程资源监控工具 - 持续监控进程的CPU、内存、线程数和文件描述符变化',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  # 通过PID监控，每秒采样一次，持续60秒
  python process_monitor.py -p 12345 -i 1 -d 60
  
  # 通过进程名监控
  python process_monitor.py -n python -i 0.5 -d 30
  
  # 无限期监控，按Ctrl+C停止
  python process_monitor.py -p 12345 -i 1
        '''
    )
    
    # 目标参数组（互斥）
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument('-p', '--pid', type=str, help='目标进程的PID')
    target_group.add_argument('-n', '--name', type=str, help='目标进程名（支持模糊匹配）')
    
    # 监控参数
    parser.add_argument('-i', '--interval', type=float, default=1.0,
                        help='采样间隔（秒），默认1.0秒')
    parser.add_argument('-d', '--duration', type=float, default=None,
                        help='监控持续时间（秒），不指定则持续运行直到手动停止')
    parser.add_argument('-o', '--output', type=str, default='process_monitor',
                        help='输出文件前缀，默认"process_monitor"')
    parser.add_argument('--no-chart', action='store_true',
                        help='不生成图表')
    
    args = parser.parse_args()
    
    # 确定目标
    target = args.pid if args.pid else args.name
    
    # 验证参数
    if args.interval <= 0:
        print("错误: 采样间隔必须大于0")
        sys.exit(1)
    
    if args.duration is not None and args.duration <= 0:
        print("错误: 持续时间必须大于0")
        sys.exit(1)
    
    # 创建监控器并启动
    monitor = ProcessMonitor(
        target=target,
        interval=args.interval,
        duration=args.duration,
        output_prefix=args.output
    )
    
    if monitor.start():
        # 保存CSV
        monitor.save_csv()
        
        # 生成图表
        if not args.no_chart:
            monitor.generate_charts()
        
        # 打印摘要
        monitor.print_summary()
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
