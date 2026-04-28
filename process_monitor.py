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
import tempfile
import platform
from datetime import datetime
from typing import List, Dict, Optional, Any, Tuple

# 在导入matplotlib之前设置缓存目录，避免警告
_mpf_config_dir: Optional[str] = None
try:
    # 检查默认matplotlib目录是否可写
    home = os.path.expanduser("~")
    default_mpf_dir = os.path.join(home, '.matplotlib')
    
    if not os.path.exists(default_mpf_dir):
        try:
            os.makedirs(default_mpf_dir, mode=0o700)
        except (OSError, PermissionError):
            # 无法创建默认目录，使用临时目录
            _mpf_config_dir = tempfile.mkdtemp(prefix='matplotlib_')
            os.environ['MPLCONFIGDIR'] = _mpf_config_dir
    elif not os.access(default_mpf_dir, os.W_OK | os.R_OK):
        # 默认目录存在但不可读写，使用临时目录
        _mpf_config_dir = tempfile.mkdtemp(prefix='matplotlib_')
        os.environ['MPLCONFIGDIR'] = _mpf_config_dir
except Exception:
    # 任何错误都使用临时目录
    _mpf_config_dir = tempfile.mkdtemp(prefix='matplotlib_')
    os.environ['MPLCONFIGDIR'] = _mpf_config_dir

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
    
    # 设置中文字体
    system = platform.system()
    if system == 'Windows':
        plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'SimSun', 'Arial Unicode MS']
    elif system == 'Darwin':  # macOS
        plt.rcParams['font.sans-serif'] = ['Arial Unicode MS', 'PingFang SC', 'STHeiti', 'Hiragino Sans GB']
    else:  # Linux
        plt.rcParams['font.sans-serif'] = ['WenQuanYi Micro Hei', 'Noto Sans CJK SC', 'Droid Sans Fallback']
    
    plt.rcParams['axes.unicode_minus'] = False  # 解决负号显示问题
    plt.rcParams['font.size'] = 10
    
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
        
        # 退出原因追踪
        self.exit_reason: str = "unknown"
        self.exit_details: str = ""
        
        # 采样间隔追踪（用于检测漂移）
        self.actual_intervals: List[float] = []
        self.missed_samples: int = 0
        self.dropped_samples: int = 0
        
        # CPU采样预热状态
        self._cpu_warmed_up: bool = False
        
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
        """采集一次进程数据
        
        注意：CPU采样依赖于之前的调用（通过_cpu_warmup预热）
        psutil.cpu_percent(interval=0) 返回自上次调用以来的CPU百分比
        """
        if not self.process:
            return None
        
        sample_time = time.time()
        
        try:
            # 检查进程是否还在运行
            if not self.process.is_running():
                print(f"\n进程 {self.pid} 已停止运行")
                return None
            
            # 获取CPU百分比（使用interval=0，返回自上次调用以来的百分比）
            # 这需要配合_cpu_warmup预热和绝对时间间隔控制才能获得准确值
            cpu_percent = self.process.cpu_percent(interval=0)
            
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
                'timestamp': sample_time,
                'datetime': datetime.fromtimestamp(sample_time).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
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
    
    def _cpu_warmup(self) -> bool:
        """CPU采样预热 - 确保首次采样能获得真实值
        
        psutil的cpu_percent工作原理:
        - 第一次调用(interval=0): 返回0.0，但记录当前时间戳
        - 第二次调用(interval=0): 返回自上次调用以来的CPU百分比
        
        改进的预热策略：
        1. 调用一次cpu_percent(interval=0) 记录基准时间
        2. 等待完整的采样间隔（确保有足够时间计算CPU百分比）
        3. 再调用一次获取真实值（如果是0，再等待并重试）
        4. 确保预热完成后第一个正式采样值不是0
        """
        try:
            # 第一次调用：记录基准时间
            self.process.cpu_percent(interval=0)
            
            # 预热间隔：至少等待0.5秒，或者采样间隔（取较大值）
            # 确保有足够时间让psutil计算准确的CPU百分比
            warmup_interval = max(self.interval, 0.5)
            
            print(f"CPU采样预热中... (等待 {warmup_interval:.1f}秒)")
            time.sleep(warmup_interval)
            
            # 第二次调用：获取预热后的CPU值
            warmup_cpu = self.process.cpu_percent(interval=0)
            
            # 如果CPU值为0，可能是进程确实空闲，也可能是预热不够
            # 再等待一小段时间并重试一次，确保不是预热问题
            retry_count = 0
            max_retries = 2
            
            while warmup_cpu == 0.0 and retry_count < max_retries:
                retry_count += 1
                retry_wait = 0.3
                print(f"  重试预热 (第{retry_count}次)... (等待 {retry_wait:.1f}秒)")
                time.sleep(retry_wait)
                warmup_cpu = self.process.cpu_percent(interval=0)
            
            if warmup_cpu > 0:
                print(f"预热完成，初始CPU采样值: {warmup_cpu:.1f}%")
            else:
                print(f"预热完成，初始CPU采样值: {warmup_cpu:.1f}% (进程可能处于空闲状态)")
            
            self._cpu_warmed_up = True
            return True
            
        except Exception as e:
            print(f"CPU预热警告: {e}")
            # 即使预热失败也要标记为已尝试，避免后续重复调用
            self._cpu_warmed_up = True
            return False
    
    def _signal_handler_with_reason(self, signum, frame):
        """处理中断信号，并记录退出原因"""
        print("\n收到停止信号 (Ctrl+C/SIGTERM)，正在停止监控...")
        self.exit_reason = "user_interrupt"
        self.exit_details = "用户手动停止 (Ctrl+C 或 SIGTERM)"
        self.running = False
    
    def start(self):
        """开始监控
        
        Returns:
            bool: 监控是否成功完成
        """
        # 设置信号处理（带退出原因）
        signal.signal(signal.SIGINT, self._signal_handler_with_reason)
        signal.signal(signal.SIGTERM, self._signal_handler_with_reason)
        
        # 重置状态
        self.samples.clear()
        self.actual_intervals.clear()
        self.missed_samples = 0
        self.dropped_samples = 0
        self.exit_reason = "unknown"
        self.exit_details = ""
        self._cpu_warmed_up = False
        
        # 查找进程
        if not self.find_process():
            self.exit_reason = "process_not_found"
            self.exit_details = "未找到目标进程"
            return False
        
        # CPU采样预热 - 确保首次采样获得真实值
        self._cpu_warmup()
        
        print(f"\n开始监控进程 {self.pid}")
        print(f"采样间隔: {self.interval}秒")
        if self.duration:
            print(f"持续时间: {self.duration}秒")
        else:
            print("持续运行，按 Ctrl+C 停止")
        print("-" * 60)
        
        self.running = True
        self.start_time = time.time()
        
        # 使用绝对时间控制采样间隔，避免漂移
        # 计算下一次采样的目标时间
        next_sample_time = self.start_time
        last_sample_time: Optional[float] = None
        sample_count = 0
        expected_sample_count = 0
        
        # 计算预期的采样点数量（用于统计遗漏）
        if self.duration:
            expected_sample_count = int(self.duration / self.interval) + 1
        
        try:
            while self.running:
                current_time = time.time()
                
                # 检查是否超过持续时间
                if self.duration and (current_time - self.start_time) >= self.duration:
                    self.exit_reason = "duration_reached"
                    self.exit_details = f"达到预设监控持续时间 ({self.duration}秒)"
                    print(f"\n{self.exit_details}，停止监控")
                    break
                
                # 检查是否到达下一次采样时间
                if current_time >= next_sample_time:
                    # 计算错过了多少个采样点
                    elapsed_since_start = current_time - self.start_time
                    expected_interval = int(elapsed_since_start / self.interval)
                    actual_interval = len(self.samples)
                    
                    if expected_interval > actual_interval:
                        missed = expected_interval - actual_interval
                        self.missed_samples += missed
                        if missed > 1:
                            print(f"\n[警告] 系统负载过高，跳过了 {missed} 个采样点")
                    
                    # 采样
                    sample = self.sample()
                    if sample:
                        # 记录实际间隔（用于分析漂移）
                        if last_sample_time is not None:
                            actual_interval = sample['timestamp'] - last_sample_time
                            self.actual_intervals.append(actual_interval)
                        
                        last_sample_time = sample['timestamp']
                        self.samples.append(sample)
                        sample_count += 1
                        
                        # 实时显示简单状态
                        status_line = (f"\r[{sample['datetime']}] "
                                      f"CPU: {sample['cpu_percent']:5.1f}% | "
                                      f"RSS: {sample['memory_rss_mb']:8.2f}MB | "
                                      f"Threads: {sample['threads']:4d} | "
                                      f"FDs: {sample['fds']:4d}")
                        print(status_line, end="", flush=True)
                        
                        # 计算下一次采样的绝对时间
                        # 使用整数倍的间隔，避免累积漂移
                        # 例如：如果间隔是1秒，采样时间应该是 0s, 1s, 2s, 3s...
                        # 而不是基于当前时间的相对时间
                        
                        # 方法1：从开始时间计算，应该在第几个间隔点
                        elapsed = sample['timestamp'] - self.start_time
                        intervals_passed = int(elapsed / self.interval)
                        next_sample_time = self.start_time + (intervals_passed + 1) * self.interval
                        
                        # 方法2：如果落后太多（超过1个间隔），直接跳到下一个整数倍间隔
                        # 这可以防止在系统负载高时累积过多延迟
                        now = time.time()
                        if now > next_sample_time + self.interval:
                            # 计算当前时间对应的间隔序号
                            intervals_since_start = int((now - self.start_time) / self.interval)
                            next_sample_time = self.start_time + (intervals_since_start + 1) * self.interval
                    else:
                        # 进程不存在或无法访问
                        if self.exit_reason == "unknown":
                            self.exit_reason = "process_terminated"
                            self.exit_details = "目标进程已终止或无法访问"
                        break
                
                # 计算需要等待的时间
                now = time.time()
                sleep_time = next_sample_time - now
                
                if sleep_time > 0:
                    # 分段睡眠，以便能够响应停止信号
                    # 每次最多睡0.1秒，然后检查状态
                    sleep_step = 0.05  # 更小的步长，响应更快
                    while sleep_time > 0 and self.running:
                        actual_sleep = min(sleep_time, sleep_step)
                        time.sleep(actual_sleep)
                        sleep_time -= actual_sleep
                else:
                    # 已经超时，立即采样（但让出一点CPU时间）
                    time.sleep(0.001)
                    
        except Exception as e:
            self.exit_reason = "error"
            self.exit_details = f"监控异常: {str(e)}"
            print(f"\n{self.exit_details}")
        finally:
            self.running = False
            
            # 如果是用户中断但还没设置原因
            if self.exit_reason == "unknown" and not self.running:
                # 检查是否是正常结束
                if self.duration:
                    self.exit_reason = "duration_reached"
                    self.exit_details = f"达到预设监控持续时间 ({self.duration}秒)"
                else:
                    self.exit_reason = "user_interrupt"
                    self.exit_details = "用户手动停止"
            
            print(f"\n\n监控结束")
            print(f"  退出原因: {self.exit_reason}")
            print(f"  退出详情: {self.exit_details}")
            print(f"  采集样本数: {len(self.samples)}")
            
            # 显示间隔统计（如果有足够数据）
            if len(self.actual_intervals) > 0:
                avg_interval = sum(self.actual_intervals) / len(self.actual_intervals)
                min_interval = min(self.actual_intervals)
                max_interval = max(self.actual_intervals)
                print(f"  实际间隔统计: 平均={avg_interval:.3f}s, 最小={min_interval:.3f}s, 最大={max_interval:.3f}s")
            
            if self.missed_samples > 0:
                print(f"  [警告] 遗漏采样点: {self.missed_samples} 个 (系统负载过高)")
            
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
        
        def stats_float(values: List[float]) -> Dict[str, float]:
            """计算浮点型指标的统计数据"""
            if not values:
                return {}
            
            v_min = min(values)
            v_max = max(values)
            v_avg = sum(values) / len(values)
            v_fluctuation = v_max - v_min
            
            return {
                'min': round(v_min, 2),
                'max': round(v_max, 2),
                'avg': round(v_avg, 2),
                'fluctuation': round(v_fluctuation, 2)
            }
        
        def stats_integer(values: List[float]) -> Dict[str, float]:
            """计算整数型指标的统计数据（平均值四舍五入取整）"""
            if not values:
                return {}
            
            v_min = min(values)
            v_max = max(values)
            v_avg = sum(values) / len(values)
            v_fluctuation = v_max - v_min
            
            return {
                'min': float(int(v_min)),
                'max': float(int(v_max)),
                'avg': float(round(v_avg)),  # 四舍五入取整
                'fluctuation': float(int(v_fluctuation))
            }
        
        return {
            'cpu_percent': stats_float(cpu_values),
            'memory_rss_mb': stats_float(rss_values),
            'threads': stats_integer(thread_values),  # 整数类型
            'fds': stats_integer(fd_values)  # 整数类型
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
        """生成分析图表 - 时间序列图"""
        if not MATPLOTLIB_AVAILABLE:
            print("matplotlib 不可用，跳过图表生成")
            return []
        
        if not self.samples:
            print("没有数据可生成图表")
            return []
        
        generated_charts = []
        
        # 准备数据
        timestamps = [datetime.fromtimestamp(s['timestamp']) for s in self.samples]
        sample_indices = list(range(len(self.samples)))
        cpu_values = [s['cpu_percent'] for s in self.samples]
        rss_values = [s['memory_rss_mb'] for s in self.samples]
        thread_values = [s['threads'] for s in self.samples]
        fd_values = [s['fds'] for s in self.samples]
        
        # ========== 图表1：时间为横轴的综合时间序列图 ==========
        fig1, axes = plt.subplots(4, 1, figsize=(14, 12))
        fig1.suptitle(f'进程监控报告 (PID: {self.pid}) - 时间序列分析', 
                      fontsize=14, fontweight='bold')
        
        # 1. CPU使用率图
        ax1 = axes[0]
        ax1.plot(timestamps, cpu_values, 'b-', linewidth=1.2, marker='o', 
                 markersize=3, alpha=0.7, label='CPU %')
        ax1.fill_between(timestamps, cpu_values, alpha=0.2, color='blue')
        ax1.set_ylabel('CPU 使用率 (%)')
        ax1.set_title('CPU 使用率趋势（时间轴）')
        ax1.grid(True, alpha=0.3, linestyle='--')
        ax1.legend(loc='upper right')
        ax1.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 2. 内存RSS图
        ax2 = axes[1]
        ax2.plot(timestamps, rss_values, 'g-', linewidth=1.2, marker='s', 
                 markersize=3, alpha=0.7, label='RSS (MB)')
        ax2.fill_between(timestamps, rss_values, alpha=0.2, color='green')
        ax2.set_ylabel('内存 RSS (MB)')
        ax2.set_title('内存使用趋势（时间轴）')
        ax2.grid(True, alpha=0.3, linestyle='--')
        ax2.legend(loc='upper right')
        ax2.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 3. 线程数图
        ax3 = axes[2]
        ax3.plot(timestamps, thread_values, 'r-', linewidth=1.2, marker='^', 
                 markersize=3, alpha=0.7, label='线程数')
        ax3.fill_between(timestamps, thread_values, alpha=0.2, color='red')
        ax3.set_ylabel('线程数量')
        ax3.set_title('线程数变化趋势（时间轴）')
        ax3.grid(True, alpha=0.3, linestyle='--')
        ax3.legend(loc='upper right')
        ax3.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 4. 文件描述符数图
        ax4 = axes[3]
        ax4.plot(timestamps, fd_values, 'purple', linewidth=1.2, marker='D', 
                 markersize=3, alpha=0.7, label='FD数')
        ax4.fill_between(timestamps, fd_values, alpha=0.2, color='purple')
        ax4.set_ylabel('文件描述符数')
        ax4.set_title('文件描述符变化趋势（时间轴）')
        ax4.set_xlabel('时间')
        ax4.grid(True, alpha=0.3, linestyle='--')
        ax4.legend(loc='upper right')
        ax4.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
        
        # 自动调整日期标签
        fig1.autofmt_xdate()
        plt.tight_layout(rect=[0, 0, 1, 0.96])
        
        # 保存时间轴图表
        time_chart = f"{self.output_prefix}_timeseries.png"
        plt.savefig(time_chart, dpi=120, bbox_inches='tight')
        generated_charts.append(time_chart)
        print(f"时间序列图表已保存到: {os.path.abspath(time_chart)}")
        plt.close(fig1)
        
        # ========== 图表2：采样序号为横轴的详细分析图 ==========
        fig2, axes2 = plt.subplots(2, 2, figsize=(14, 10))
        fig2.suptitle(f'进程监控报告 (PID: {self.pid}) - 采样点详细分析', 
                      fontsize=14, fontweight='bold')
        
        # CPU使用率（采样序号横轴）
        ax_cpu = axes2[0, 0]
        ax_cpu.plot(sample_indices, cpu_values, 'b-', linewidth=1.5, alpha=0.8)
        ax_cpu.scatter(sample_indices, cpu_values, c=cpu_values, cmap='Blues', 
                       alpha=0.7, s=40, edgecolors='none')
        ax_cpu.set_xlabel('采样序号')
        ax_cpu.set_ylabel('CPU 使用率 (%)')
        ax_cpu.set_title('CPU 使用率（采样序号）')
        ax_cpu.grid(True, alpha=0.3, linestyle='--')
        
        # 内存使用（采样序号横轴）
        ax_mem = axes2[0, 1]
        ax_mem.plot(sample_indices, rss_values, 'g-', linewidth=1.5, alpha=0.8)
        ax_mem.scatter(sample_indices, rss_values, c=rss_values, cmap='Greens', 
                       alpha=0.7, s=40, edgecolors='none')
        ax_mem.set_xlabel('采样序号')
        ax_mem.set_ylabel('内存 RSS (MB)')
        ax_mem.set_title('内存使用（采样序号）')
        ax_mem.grid(True, alpha=0.3, linestyle='--')
        
        # 线程数（采样序号横轴）
        ax_thread = axes2[1, 0]
        ax_thread.step(sample_indices, thread_values, 'r-', linewidth=1.5, 
                       where='post', alpha=0.8)
        ax_thread.scatter(sample_indices, thread_values, c='red', alpha=0.7, s=40)
        ax_thread.set_xlabel('采样序号')
        ax_thread.set_ylabel('线程数量')
        ax_thread.set_title('线程数变化（采样序号）')
        ax_thread.grid(True, alpha=0.3, linestyle='--')
        
        # 文件描述符数（采样序号横轴）
        ax_fd = axes2[1, 1]
        ax_fd.step(sample_indices, fd_values, 'purple', linewidth=1.5, 
                   where='post', alpha=0.8)
        ax_fd.scatter(sample_indices, fd_values, c='purple', alpha=0.7, s=40)
        ax_fd.set_xlabel('采样序号')
        ax_fd.set_ylabel('文件描述符数')
        ax_fd.set_title('文件描述符变化（采样序号）')
        ax_fd.grid(True, alpha=0.3, linestyle='--')
        
        plt.tight_layout(rect=[0, 0, 1, 0.96])
        
        # 保存采样序号图表
        sample_chart = f"{self.output_prefix}_sampling.png"
        plt.savefig(sample_chart, dpi=120, bbox_inches='tight')
        generated_charts.append(sample_chart)
        print(f"采样点分析图表已保存到: {os.path.abspath(sample_chart)}")
        plt.close(fig2)
        
        return generated_charts
    
    def print_summary(self):
        """打印统计摘要"""
        stats = self.calculate_statistics()
        
        print("\n" + "=" * 60)
        print("监控统计摘要")
        print("=" * 60)
        
        # 显示退出原因
        print(f"\n【监控结果】")
        print(f"  退出原因: {self.exit_reason}")
        print(f"  退出详情: {self.exit_details}")
        print(f"  采集样本数: {len(self.samples)}")
        
        if self.missed_samples > 0:
            print(f"  [警告] 遗漏采样点: {self.missed_samples} 个")
        
        if not stats:
            print("\n没有数据可生成详细统计")
            print("\n" + "=" * 60)
            return
        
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
        print(f"  平均值: {int(threads['avg']):>6d}")
        print(f"  波动幅度: {int(threads['fluctuation']):>6d}")
        
        print("\n【文件描述符数】")
        fds = stats['fds']
        print(f"  最小值: {int(fds['min']):>6d}")
        print(f"  最大值: {int(fds['max']):>6d}")
        print(f"  平均值: {int(fds['avg']):>6d}")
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
