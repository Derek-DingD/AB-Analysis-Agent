/**
 * 聊天区域粒子背景组件
 * 专为聊天区域设计的粒子动画和光晕球体效果
 */

import React, { useEffect, useRef } from 'react';

// 粒子配置 - 调整以适应聊天区域
const PARTICLE_CONFIG = {
  count: 60, // 减少粒子数量，因为区域较小
  maxDist: 100,
  speed: 0.2,
  dotRadius: 1.2,
  dotAlpha: 0.25,
  lineAlpha: 0.08,
};

export default function ChatParticleBackground() {
  const canvasRef = useRef(null);
  const animationFrameRef = useRef(null);
  const particlesRef = useRef([]);

  useEffect(() => {
    // 初始化粒子
    const initParticles = (width, height) => {
      const particles = [];
      for (let i = 0; i < PARTICLE_CONFIG.count; i++) {
        particles.push({
          x: Math.random() * width,
          y: Math.random() * height,
          vx: (Math.random() - 0.5) * PARTICLE_CONFIG.speed,
          vy: (Math.random() - 0.5) * PARTICLE_CONFIG.speed,
          radius: Math.random() * 1.5 + 0.5,
        });
      }
      return particles;
    };

    // 绘制粒子系统
    const drawParticles = (ctx, width, height) => {
      const particles = particlesRef.current;

      // 清除画布
      ctx.clearRect(0, 0, width, height);

      // 绘制连接线
      for (let i = 0; i < particles.length; i++) {
        for (let j = i + 1; j < particles.length; j++) {
          const dx = particles[i].x - particles[j].x;
          const dy = particles[i].y - particles[j].y;
          const dist = Math.sqrt(dx * dx + dy * dy);

          if (dist < PARTICLE_CONFIG.maxDist) {
            ctx.beginPath();
            ctx.strokeStyle = `rgba(255, 255, 255, ${
              PARTICLE_CONFIG.lineAlpha * (1 - dist / PARTICLE_CONFIG.maxDist)
            })`;
            ctx.lineWidth = 0.4;
            ctx.moveTo(particles[i].x, particles[i].y);
            ctx.lineTo(particles[j].x, particles[j].y);
            ctx.stroke();
          }
        }
      }

      // 更新和绘制粒子
      particles.forEach((particle) => {
        // 更新位置
        particle.x += particle.vx;
        particle.y += particle.vy;

        // 边界处理（环绕）
        if (particle.x < 0) particle.x = width;
        if (particle.x > width) particle.x = 0;
        if (particle.y < 0) particle.y = height;
        if (particle.y > height) particle.y = 0;

        // 绘制粒子
        ctx.beginPath();
        ctx.arc(particle.x, particle.y, particle.radius, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255, 255, 255, ${PARTICLE_CONFIG.dotAlpha})`;
        ctx.fill();
      });
    };

    // 动画循环
    const animate = (ctx, width, height) => {
      drawParticles(ctx, width, height);
      animationFrameRef.current = requestAnimationFrame(() => animate(ctx, width, height));
    };

    const canvas = canvasRef.current;
    if (!canvas) {
      console.error('ChatParticleBackground: canvas ref is null');
      return;
    }

    const ctx = canvas.getContext('2d');
    if (!ctx) {
      console.error('ChatParticleBackground: could not get 2d context');
      return;
    }

    // 设置画布尺寸
    const setCanvasSize = () => {
      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();

      canvas.width = rect.width * dpr;
      canvas.height = rect.height * dpr;

      ctx.scale(dpr, dpr);

      // 重置画布实际显示尺寸
      canvas.style.width = `${rect.width}px`;
      canvas.style.height = `${rect.height}px`;

      return { width: rect.width, height: rect.height };
    };

    // 初始化
    const { width, height } = setCanvasSize();
    console.log(`ChatParticleBackground: canvas size ${width}x${height}`);
    particlesRef.current = initParticles(width, height);

    // 开始动画
    animate(ctx, width, height);

    // 窗口大小调整处理
    const handleResize = () => {
      const { width: newWidth, height: newHeight } = setCanvasSize();
      particlesRef.current = initParticles(newWidth, newHeight);
    };

    window.addEventListener('resize', handleResize);

    // 清理函数
    return () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
      window.removeEventListener('resize', handleResize);
    };
  }, []);

  console.log('ChatParticleBackground rendering');

  return (
    <div className="chat-particle-background">
      {/* 环境光晕球体 - 调整为聊天区域内的位置 */}
      <div className="chat-orb chat-orb-1"></div>
      <div className="chat-orb chat-orb-2"></div>
      <div className="chat-orb chat-orb-3"></div>

      {/* 粒子网络画布 */}
      <canvas
        ref={canvasRef}
        className="chat-particle-canvas"
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          width: '100%',
          height: '100%',
          pointerEvents: 'none',
          zIndex: 0,
        }}
      />
    </div>
  );
}