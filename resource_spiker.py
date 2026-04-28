#!/usr/bin/env python3
"""
资源波动测试脚本
模拟CPU、内存、线程数和文件描述符的规律性波动，用于测试监控工具
"""

import time
import threading
import os
import sys
import tempfile
import math
import signal
from typing import List, Optional


class ResourceSpiker:
    """资源波动生成器"""
    
    def __init__(self, 
                 cpu_cycle: int = 10,
                 mem_cycle: int = 15,
                 thread_cycle: int = 20,
                 duration: Optional[int] = None):
        """
        初始化资源波动生成器
        
        Args:
            cpu_cycle: CPU波动周期（秒）
            mem_cycle: 内存波动周期（秒）
            thread_cycle: 线程波动周期（秒）
            duration: 总运行时间（秒），None表示无限运行
        """
        self.cpu_cycle = cpu_cycle
        self.mem_cycle = mem_cycle
        self.thread_cycle = thread_cycle
        self.duration = duration
        
        self.running = True
        self.threads: List[threading.Thread] = []
        self.worker_stop_events: List[threading.Event] = []  # 用于停止工作线程的事件
        self.memory_blocks: List[bytearray] = []
        self.open_fds: List[int] = []
        self.temp_dir = tempfile.mkdtemp(prefix="spiker_")
        
    def signal_handler(self, signum, frame):
        """处理中断信号"""
        print("\n收到停止信号，正在清理资源...")
        self.running = False
        
    def cpu_intensive_task(self, duration: float):
        """
        CPU密集型任务，持续指定时间
        使用数学计算来消耗CPU
        """
        start = time.time()
        while time.time() - start < duration and self.running:
            # 进行一些数学计算来消耗CPU
            result = 0.0
            for i in range(10000):
                result += math.sin(i) * math.cos(i) * math.tan(i)
            # 短暂休眠以允许其他线程运行
            time.sleep(0.01)
    
    def allocate_memory(self, size_mb: int):
        """分配内存"""
        try:
            # 分配指定大小的内存块
            block = bytearray(size_mb * 1024 * 1024)
            # 写入数据以确保内存实际被分配
            for i in range(len(block)):
                block[i] = i % 256
            self.memory_blocks.append(block)
            print(f"[内存] 已分配 {size_mb} MB，当前: {len(self.memory_blocks) * size_mb} MB")
        except MemoryError:
            print("[内存] 内存分配失败，内存不足")
    
    def release_memory(self):
        """释放内存"""
        if self.memory_blocks:
            released = len(self.memory_blocks)
            self.memory_blocks.clear()
            print(f"[内存] 已释放 {released} 个内存块")
    
    def create_threads(self, count: int):
        """创建工作线程"""
        for i in range(count):
            # 为每个线程创建一个独立的停止事件
            stop_event = threading.Event()
            t = threading.Thread(
                target=self._worker_thread,
                args=(stop_event,),
                name=f"SpikerThread-{len(self.threads)+i+1}",
                daemon=True
            )
            t.start()
            self.threads.append(t)
            self.worker_stop_events.append(stop_event)
        print(f"[线程] 已创建 {count} 个线程，当前: {len(self.threads)} 个")
    
    def _worker_thread(self, stop_event: threading.Event):
        """工作线程函数 - 持续运行直到被停止
        
        Args:
            stop_event: 用于通知线程停止的事件
        """
        while not stop_event.is_set() and self.running:
            # 进行一些轻量级计算
            _ = sum(range(100))
            # 使用 wait 替代 sleep，以便可以立即响应停止事件
            stop_event.wait(timeout=0.1)
    
    def stop_threads(self):
        """停止所有线程 - 真正终止线程并等待它们结束"""
        old_count = len(self.threads)
        if old_count == 0:
            return
        
        print(f"[线程] 正在停止 {old_count} 个线程...")
        
        # 1. 设置所有停止事件
        for event in self.worker_stop_events:
            event.set()
        
        # 2. 等待所有线程结束（最多等待2秒）
        for i, t in enumerate(self.threads):
            try:
                t.join(timeout=2.0)
                if t.is_alive():
                    print(f"[线程] 警告: 线程 {i+1} 未能在超时时间内结束")
            except Exception as e:
                print(f"[线程] 等待线程结束时出错: {e}")
        
        # 3. 清空列表
        self.threads.clear()
        self.worker_stop_events.clear()
        
        print(f"[线程] 已停止 {old_count} 个线程，当前: {len(self.threads)} 个")
    
    def open_files(self, count: int):
        """打开临时文件"""
        for i in range(count):
            try:
                fd = os.open(
                    os.path.join(self.temp_dir, f"file_{len(self.open_fds)+i+1}.tmp"),
                    os.O_RDWR | os.O_CREAT
                )
                # 写入一些数据
                os.write(fd, b"x" * 1024)
                self.open_fds.append(fd)
            except Exception as e:
                print(f"[文件] 打开文件失败: {e}")
        print(f"[文件] 已打开 {count} 个文件，当前: {len(self.open_fds)} 个")
    
    def close_files(self):
        """关闭所有打开的文件"""
        for fd in self.open_fds:
            try:
                os.close(fd)
            except Exception:
                pass
        old_count = len(self.open_fds)
        self.open_fds = []
        print(f"[文件] 已关闭 {old_count} 个文件")
    
    def cleanup(self):
        """清理所有资源"""
        self.running = False
        time.sleep(0.5)
        
        # 关闭文件
        self.close_files()
        
        # 释放内存
        self.release_memory()
        
        # 删除临时目录
        try:
            import shutil
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        except Exception:
            pass
        
        print("资源清理完成")
    
    def run(self):
        """主运行循环"""
        print("=" * 60)
        print("资源波动测试脚本启动")
        print("=" * 60)
        print(f"CPU波动周期: {self.cpu_cycle} 秒")
        print(f"内存波动周期: {self.mem_cycle} 秒")
        print(f"线程波动周期: {self.thread_cycle} 秒")
        if self.duration:
            print(f"总运行时间: {self.duration} 秒")
        else:
            print("总运行时间: 无限（按 Ctrl+C 停止）")
        print("=" * 60)
        
        # 设置信号处理
        signal.signal(signal.SIGINT, self.signal_handler)
        signal.signal(signal.SIGTERM, self.signal_handler)
        
        start_time = time.time()
        cycle_count = 0
        
        try:
            while self.running:
                # 检查是否超过总运行时间
                if self.duration and (time.time() - start_time) >= self.duration:
                    print(f"\n达到总运行时间 {self.duration} 秒，停止运行")
                    break
                
                cycle_count += 1
                print(f"\n--- 第 {cycle_count} 轮波动周期开始 ({time.strftime('%H:%M:%S')}) ---")
                
                # ========== CPU 波动 ==========
                # 高CPU阶段（前半周期）
                print(f"\n[CPU] 进入高CPU阶段（持续 {self.cpu_cycle // 2} 秒）")
                cpu_high_duration = self.cpu_cycle // 2
                self.cpu_intensive_task(cpu_high_duration)
                
                # 低CPU阶段（后半周期）
                print(f"[CPU] 进入低CPU阶段（持续 {self.cpu_cycle // 2} 秒）")
                time.sleep(self.cpu_cycle // 2)
                
                # ========== 内存波动 ==========
                if cycle_count % 2 == 1:
                    # 奇数周期：分配内存
                    mem_size = 50  # 每次分配50MB
                    print(f"\n[内存] 分配 {mem_size} MB 内存")
                    self.allocate_memory(mem_size)
                else:
                    # 偶数周期：释放内存
                    print("\n[内存] 释放所有内存")
                    self.release_memory()
                
                # ========== 线程波动 ==========
                if cycle_count % 3 == 1:
                    # 每3个周期的第1个：创建线程
                    thread_count = 10
                    print(f"\n[线程] 创建 {thread_count} 个工作线程")
                    self.create_threads(thread_count)
                elif cycle_count % 3 == 0:
                    # 每3个周期的最后一个：停止线程
                    print("\n[线程] 停止所有工作线程")
                    self.stop_threads()
                
                # ========== 文件描述符波动 ==========
                if cycle_count % 4 == 1:
                    # 每4个周期的第1个：打开文件
                    file_count = 20
                    print(f"\n[文件] 打开 {file_count} 个临时文件")
                    self.open_files(file_count)
                elif cycle_count % 4 == 0:
                    # 每4个周期的最后一个：关闭文件
                    print("\n[文件] 关闭所有文件")
                    self.close_files()
                
                # 每个周期之间的短暂休息
                time.sleep(1)
                
        except Exception as e:
            print(f"\n运行错误: {e}")
        finally:
            self.cleanup()
            print("资源波动测试脚本结束")


def main():
    """主函数"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='资源波动测试脚本 - 模拟CPU、内存、线程和文件描述符的规律性波动',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  # 运行默认波动测试30秒
  python resource_spiker.py -d 30
  
  # 自定义波动周期
  python resource_spiker.py --cpu-cycle 5 --mem-cycle 10 -d 60
        '''
    )
    
    parser.add_argument('-c', '--cpu-cycle', type=int, default=10,
                        help='CPU波动周期（秒），默认10秒')
    parser.add_argument('-m', '--mem-cycle', type=int, default=15,
                        help='内存波动周期（秒），默认15秒')
    parser.add_argument('-t', '--thread-cycle', type=int, default=20,
                        help='线程波动周期（秒），默认20秒')
    parser.add_argument('-d', '--duration', type=int, default=None,
                        help='总运行时间（秒），不指定则无限运行')
    
    args = parser.parse_args()
    
    spiker = ResourceSpiker(
        cpu_cycle=args.cpu_cycle,
        mem_cycle=args.mem_cycle,
        thread_cycle=args.thread_cycle,
        duration=args.duration
    )
    
    spiker.run()
    return 0


if __name__ == '__main__':
    sys.exit(main())
