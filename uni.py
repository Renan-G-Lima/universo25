"""
Universo 1 - Simulação [1.6]
Arquivo único - Pygame
Versão: 1.6 (movimentação fluída com steering, herança genética, fome individual, tooltip em PT-BR)

Principais mudanças desta versão:
- Movimentação muito mais fluída: comportamento de steering (seek, arrive, separation, wander)
- Velocidades medidas em pixels/segundo (mapa 1800x1020) — genes mapeados para velocidade prática
- 60 ratos iniciais (30M / 30F), 160 fontes de comida fixas, respawn 10s
- Fome individual, genes em [-1,1], herança 50/50 com mutação leve
- Reproduções mais prováveis se condições favoráveis
- Hover mostra tooltip com atributos (nome, sexo, fome, idade, DNA)
- HUD em português, botão de tela cheia, toggle comida, pause, log em log.txt
- Tudo otimizado para ser interativo e observável

Executar:
    pip install pygame
    python universo1_simulacao_1_6.py
"""

import pygame
import random
import math
import time
import os
from datetime import datetime

# ---------------------------
# CONFIGURAÇÕES GLOBAIS
# ---------------------------
LARGURA, ALTURA = 1800, 1020
FPS = 60

RATOS_INICIAIS = 120
MACHOS_INICIAIS = RATOS_INICIAIS // 2
FONTES_COMIDA_INICIAIS = 360
RESPAWN_COMIDA_SEG = 10.0

# interação
DISTANCIA_COMER = 12
DISTANCIA_REPRODUCAO = 22
DISTANCIA_ATAQUE = 14
TEMPO_JUVENIL_SEG = 22.0
COOLDOWN_REPRO_SEG = 20.0  # reprodução um pouco mais frequente

# fome: 0..120 (120 = morte)
FOME_MIN = 0.0
FOME_MAX = 120.0
FOME_ATAQUE_LIMITE = 92.0
FOME_REDUZ_APOS_COMER = 80.0

# ataque
PROB_BASE_MATAR = 0.35
RECUPERA_FOME_POS_ATAQUE = 45.0
CUSTO_ENERGIA_ATAQUE = 6.0

# reprodução
NINHADA_MIN = 2
NINHADA_MAX = 5
PROB_BASE_REPRO = 0.45  # mais alta para incentivar filhotes

# steering
MAX_FORCE = 500.0  # força máxima de ajuste (usado com dt)
SEPARATION_RADIUS = 20.0
SEPARATION_STRENGTH = 80.0
ARRIVE_SLOW_RADIUS = 80.0
WANDER_STRENGTH = 120.0

# visuais
RAIO_ADULTO = 6
RAIO_JUV = 4

COR_FUNDO = (18, 18, 20)
COR_COMIDA = (34, 139, 34)
COR_MACHO = (100, 149, 237)
COR_MACHO_JUV = (160, 200, 250)
COR_FEMEA = (255, 182, 193)
COR_FEMEA_JUV = (255, 205, 210)
COR_MORTO = (90, 90, 90)
COR_TINTA_ESTRESSE = (220, 50, 50)
COR_HUD_BG = (12, 12, 12)
COR_TEXTO = (230, 230, 230)
COR_BTN = (50, 50, 60)
COR_BTN_ATIVO = (95, 95, 125)

ARQUIVO_LOG = "log.txt"

# ---------------------------
# UTILITÁRIOS
# ---------------------------
def limitar(v, a, b):
    return max(a, min(b, v))

def distancia(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])

def agora():
    return time.time()

# ---------------------------
# DNA / Genes [-1..1]
# ---------------------------
NOMES_GENES = ["velocidade", "resistencia_fome", "visao", "agressividade", "sociabilidade", "fertilidade"]

def gene_aleatorio():
    return limitar(random.uniform(-1.0, 1.0), -1.0, 1.0)

def gene_mistura(g1, g2, mutacao=0.08):
    base = g1 if random.random() < 0.5 else g2
    base += random.uniform(-mutacao, mutacao)
    return limitar(base, -1.0, 1.0)

# conversores gene -> parâmetro numérico
def gene_para_velocidade_pixels_por_seg(g):
    # mapa g (-1..1) para velocidade (px/s), calibrado para o mapa 1800x1020.
    # Queremos que ratos rápidos cruzem a tela ~10-15s: top ~160-220 px/s
    # lento ~30-60 px/s
    # mapeamento: -1 -> 40 px/s ; 0 -> 100 px/s ; 1 -> 220 px/s
    return 130.0 + 90.0 * g  # g=-1 => 40 ; g=0 => 130 ; g=1 => 220

def gene_para_fator_fome(g):
    # maior gene -> mais resistente -> aumenta menos a fome
    # retorno multiplicador da taxa base (0.6..1.4 invertido)
    return 1.0 - 0.25 * g

def gene_para_visao_pixels(g):
    # visão entre 60 e 260 px
    return int(160 + 100 * g)

def gene_para_prob_agressividade(g):
    return (g + 1.0) / 2.0

def gene_para_sociabilidade(g):
    return g  # usado diretamente

def gene_para_fertilidade_mul(g):
    return 1.0 + 0.45 * g  # 0.55 .. 1.45

# ---------------------------
# Fonte de comida fixa
# ---------------------------
class FonteComida:
    def __init__(self, x, y):
        self.x = float(x)
        self.y = float(y)
        self.disponivel = True
        self.ultima_consumida = 0.0

    def pos(self):
        return (self.x, self.y)

    def consumir(self):
        if not self.disponivel:
            return False
        self.disponivel = False
        self.ultima_consumida = agora()
        return True

    def tentar_respawn(self):
        if not self.disponivel and (agora() - self.ultima_consumida >= RESPAWN_COMIDA_SEG):
            self.disponivel = True

# ---------------------------
# Rato (agente) com steering
# ---------------------------
class Rato:
    contador_machos = 0
    contador_femeas = 0

    def __init__(self, x, y, sexo, ambiente, juvenil=False, dna=None, pais=None):
        # identidade
        if sexo == 'M':
            Rato.contador_machos += 1
            self.nome = f"M{Rato.contador_machos}"
        else:
            Rato.contador_femeas += 1
            self.nome = f"F{Rato.contador_femeas}"

        self.sexo = sexo
        self.ambiente = ambiente
        self.x = float(x)
        self.y = float(y)

        # física
        self.vx = 0.0
        self.vy = 0.0

        # estado
        self.juvenil = juvenil
        self.nascimento = agora()
        self.idade_seg = 0.0
        self.vivo = True

        # fome, energia
        if juvenil:
            self.fome = random.uniform(50, 95)
        else:
            self.fome = random.uniform(5, 35)
        self.energia = random.uniform(50, 120)
        self.estresse = 0.0

        # reprodução
        self.ultimo_repro = agora() - random.uniform(0, COOLDOWN_REPRO_SEG)

        # estatísticas
        self.n_ataques = 0
        self.n_assassinatos = 0
        self.filhos = 0

        # DNA
        if dna:
            self.dna = dna.copy()
        else:
            self.dna = {g: gene_aleatorio() for g in NOMES_GENES}

        # parâmetros derivados (recalcular após mutação/herança)
        self.recalcular_parametros()

        self.raio = RAIO_JUV if self.juvenil else RAIO_ADULTO
        self.alvo = None  # (x,y)
        self.tipo_alvo = None  # "comida" | "parceiro" | None
        self.pais = pais if pais else []

    def recalcular_parametros(self):
        self.velocidade_max = gene_para_velocidade_pixels_por_seg(self.dna["velocidade"])
        self.fator_fome = gene_para_fator_fome(self.dna["resistencia_fome"])
        self.visao = gene_para_visao_pixels(self.dna["visao"])
        self.agressividade = gene_para_prob_agressividade(self.dna["agressividade"])
        self.sociabilidade = gene_para_sociabilidade(self.dna["sociabilidade"])
        self.fertilidade = gene_para_fertilidade_mul(self.dna["fertilidade"])

    def adulto(self):
        return (not self.juvenil) and ((agora() - self.nascimento) >= TEMPO_JUVENIL_SEG)

    # steering helpers
    def vetor_normalizado(self, vx, vy):
        mag = math.hypot(vx, vy)
        if mag < 1e-6:
            return 0.0, 0.0
        return vx / mag, vy / mag

    def limitar_forca(self, fx, fy, maxf):
        mag = math.hypot(fx, fy)
        if mag > maxf and mag > 1e-9:
            f = maxf / mag
            return fx * f, fy * f
        return fx, fy

    def aplicar_steering(self, fx, fy, dt):
        # fx,fy são acelerações/forças desejadas (px/s^2 aprox). Integrar na velocidade.
        # Limitamos a força e aplicamos ao velocity.
        fx, fy = self.limitar_forca(fx, fy, MAX_FORCE)
        # Euler integration: v += a * dt
        self.vx += fx * dt
        self.vy += fy * dt
        # limitar velocidade pelo vel_max
        vel_mag = math.hypot(self.vx, self.vy)
        if vel_mag > self.velocidade_max:
            scale = self.velocidade_max / vel_mag
            self.vx *= scale
            self.vy *= scale
        # aplicar movimento (pos += v * dt)
        self.x += self.vx * dt
        self.y += self.vy * dt
        # manter dentro do mapa
        self.x = limitar(self.x, 2, LARGURA - 2)
        self.y = limitar(self.y, 2, ALTURA - 2)

    def passo(self, dt):
        if not self.vivo:
            return

        self.idade_seg = agora() - self.nascimento

        # Fome cresce por segundo modulada pelo gene de resistência
        taxa_base_fome_seg = 0.45  # reduzida para dar tempo de encontrar comida
        self.fome = limitar(self.fome + taxa_base_fome_seg * self.fator_fome * dt, 0.0, FOME_MAX)

        # maturação juvenil
        if self.juvenil and (agora() - self.nascimento >= TEMPO_JUVENIL_SEG):
            self.juvenil = False
            self.raio = RAIO_ADULTO

        # DECISÕES (prioridade) -> gerar forças de steering
        fx_total = 0.0
        fy_total = 0.0

        # 1) fome: buscar comida se acima do limiar adaptado
        limiar_busca = 60.0 + (self.dna["resistencia_fome"] * 18.0)
        if self.fome >= limiar_busca:
            fonte = self.ambiente.encontrar_comida_mais_proxima(self.x, self.y, maxdist=self.visao)
            if fonte:
                # SEEK com arrive (suaviza ao aproximar)
                fx, fy = self.force_seek_arrive((fonte.x, fonte.y), dt)
                fx_total += fx
                fy_total += fy
                self.tipo_alvo = "comida"
                self.alvo = (fonte.x, fonte.y)
                # se suficientemente perto, comer
                if distancia((self.x, self.y), (fonte.x, fonte.y)) <= DISTANCIA_COMER:
                    if fonte.consumir():
                        self.comer()
            else:
                # sem comida visível -> wander/pânico + separation
                wx, wy = self.force_wander(dt, intensidade=1.4)
                fx_total += wx
                fy_total += wy
        else:
            # 2) reprodução: se adulto e condições físicas e ambiente abundante
            if self.adulto() and (agora() - self.ultimo_repro >= COOLDOWN_REPRO_SEG) and self.fome < 40 and self.energia > 45:
                if self.ambiente.comida_por_rato() >= 5:
                    parceiro = self.ambiente.encontrar_parceiro_proximo(self, DISTANCIA_REPRODUCAO * 4)
                    if parceiro:
                        fx, fy = self.force_seek_arrive((parceiro.x, parceiro.y), dt)
                        fx_total += fx
                        fy_total += fy
                        self.tipo_alvo = "parceiro"
                        self.alvo = (parceiro.x, parceiro.y)
                        if distancia((self.x, self.y), (parceiro.x, parceiro.y)) <= 6:
                            self.tentar_reproduzir_com(parceiro)
                    else:
                        # social movement toward group if sociability positive, else mild wander
                        smx, smy = self.force_social(dt)
                        fx_total += smx
                        fy_total += smy
                else:
                    smx, smy = self.force_social(dt)
                    fx_total += smx
                    fy_total += smy
            else:
                # 3) comportamento social/explorar
                smx, smy = self.force_social(dt)
                fx_total += smx
                fy_total += smy

        # separation: evita aglomeração (aplicado sempre)
        sx, sy = self.force_separation()
        fx_total += sx * SEPARATION_STRENGTH
        fy_total += sy * SEPARATION_STRENGTH

        # aplicar steering total
        self.aplicar_steering(fx_total, fy_total, dt)

        # agressão se muito faminto e gene alto
        if self.fome >= FOME_ATAQUE_LIMITE and self.agressividade > 0.18:
            vitima = self.ambiente.encontrar_vizinho_vulneravel(self, DISTANCIA_ATAQUE)
            if vitima:
                p_ataque = 0.02 + (self.agressividade * 0.6) + ((self.fome - FOME_ATAQUE_LIMITE) / 180.0)
                if random.random() < p_ataque:
                    self.atacar(vitima)

        # atualizações finais (stress/energia)
        vizinhos_qt = self.ambiente.contar_vizinhos_vivos(self, 50)
        self.estresse = limitar(self.estresse + max(0.0, (vizinhos_qt - 6) * 0.03) + (self.fome / 100.0) * 0.02, 0, 400)
        # energia reduz por movimento e fome
        movimento_intens = math.hypot(self.vx, self.vy)
        self.energia = limitar(self.energia - 0.005 * dt * movimento_intens - (self.fome / 200.0) * dt, 0, 800)
        if self.energia <= 0 or self.fome >= FOME_MAX:
            self.morrer("inanição" if self.fome >= FOME_MAX else "exaustão")

    # steering behaviors:
    def force_seek_arrive(self, target, dt):
        tx, ty = target
        dx = tx - self.x
        dy = ty - self.y
        d = math.hypot(dx, dy)
        if d < 1e-6:
            return 0.0, 0.0
        # desired speed: max, but slow down when within ARRIVE_SLOW_RADIUS
        desired_speed = self.velocidade_max
        if d < ARRIVE_SLOW_RADIUS:
            desired_speed = self.velocidade_max * (d / ARRIVE_SLOW_RADIUS)
        # desired velocity
        nx, ny = dx / d, dy / d
        desired_vx = nx * desired_speed
        desired_vy = ny * desired_speed
        # steering = desired - current_velocity (we want acceleration)
        steer_x = desired_vx - self.vx
        steer_y = desired_vy - self.vy
        # scale down by dt to keep stable
        return steer_x, steer_y

    def force_wander(self, dt, intensidade=1.0):
        ang = random.random() * math.tau
        mag = self.velocidade_max * 0.6 * intensidade
        wx = math.cos(ang) * mag
        wy = math.sin(ang) * mag
        # steering towards wander vector (desired - current)
        return wx - self.vx, wy - self.vy

    def force_separation(self):
        # compute vector away from neighbors within SEPARATION_RADIUS
        sx = 0.0
        sy = 0.0
        count = 0
        for other in self.ambiente.ratos:
            if other is self or not other.vivo:
                continue
            d = distancia((self.x, self.y), (other.x, other.y))
            if d < 1e-6:
                continue
            if d < SEPARATION_RADIUS:
                # direction away weighted by closeness
                dx = self.x - other.x
                dy = self.y - other.y
                inv = (SEPARATION_RADIUS - d) / SEPARATION_RADIUS
                sx += (dx / d) * inv
                sy += (dy / d) * inv
                count += 1
        if count == 0:
            return 0.0, 0.0
        return sx / count, sy / count

    def force_social(self, dt):
        # if sociability positive -> move toward centroid of neighbors (within vision)
        # else -> mild flee from centroid
        vizinhos = self.ambiente.vizinhos_dentro(self, self.visao)
        if not vizinhos:
            # small wander to explore
            return self.force_wander(dt, intensidade=0.6)
        avgx = sum(v.x for v in vizinhos) / len(vizinhos)
        avgy = sum(v.y for v in vizinhos) / len(vizinhos)
        dx = avgx - self.x
        dy = avgy - self.y
        d = math.hypot(dx, dy)
        if d < 1e-6:
            return 0.0, 0.0
        nx, ny = dx / d, dy / d
        desired_speed = self.velocidade_max * (0.9 if self.sociabilidade >= 0 else 0.6)
        if self.sociabilidade >= 0:
            desired_vx = nx * desired_speed
            desired_vy = ny * desired_speed
        else:
            desired_vx = -nx * desired_speed * 0.6
            desired_vy = -ny * desired_speed * 0.6
        steer_x = desired_vx - self.vx
        steer_y = desired_vy - self.vy
        return steer_x, steer_y

    # ações
    def comer(self):
        self.fome = limitar(self.fome - FOME_REDUZ_APOS_COMER, 0.0, FOME_MAX)
        self.fome = max(0.0, self.fome)
        self.energia = limitar(self.energia + 28.0, 0.0, 800.0)
        self.estresse = limitar(self.estresse - 16.0, 0.0, 800.0)
        self.alvo = None
        self.tipo_alvo = None
        self.ambiente.registrar_evento_comida(self)

    def tentar_reproduzir_com(self, parceiro):
        if not (self.vivo and parceiro.vivo):
            return False
        if self.juvenil or parceiro.juvenil:
            return False
        if self.fome > 48 or parceiro.fome > 48:
            return False
        if self.energia < 50 or parceiro.energia < 50:
            return False
        if (agora() - self.ultimo_repro) < COOLDOWN_REPRO_SEG or (agora() - parceiro.ultimo_repro) < COOLDOWN_REPRO_SEG:
            return False
        fertil = (self.fertilidade + parceiro.fertilidade) / 2.0
        prob = PROB_BASE_REPRO * fertil
        if random.random() < prob:
            mae = self if self.sexo == 'F' else parceiro
            pai = parceiro if mae is self else self
            mae.parir(pai)
            self.ultimo_repro = agora()
            parceiro.ultimo_repro = agora()
            return True
        return False

    def parir(self, pai):
        n = random.randint(NINHADA_MIN, NINHADA_MAX)
        efetivo = max(1, n - int(self.estresse / 36.0))
        for _ in range(efetivo):
            sx = limitar(self.x + random.uniform(-10, 10), 6, LARGURA - 6)
            sy = limitar(self.y + random.uniform(-10, 10), 6, ALTURA - 6)
            sexo = random.choice(['M', 'F'])
            dna_filho = {}
            for g in NOMES_GENES:
                dna_filho[g] = gene_mistura(self.dna[g], pai.dna[g], mutacao=0.06)
            filho = Rato(sx, sy, sexo, self.ambiente, juvenil=True, dna=dna_filho, pais=[self.nome, pai.nome])
            filho.fome = random.uniform(45, 95)
            filho.energia = random.uniform(20, 70)
            filho.recalcular_parametros()
            self.ambiente.adicionar_rato(filho)
            self.filhos += 1
        self.estresse = limitar(self.estresse + 8.0, 0.0, 800.0)
        self.ambiente.registrar_repro(pai, self, efetivo)

    def atacar(self, vitima):
        if not vitima.vivo:
            return False
        self.n_ataques += 1
        self.energia = limitar(self.energia - CUSTO_ENERGIA_ATAQUE, 0.0, 800.0)
        prob_matar = PROB_BASE_MATAR + (self.agressividade * 0.55) + ((self.fome - FOME_ATAQUE_LIMITE) / 160.0)
        prob_matar = limitar(prob_matar, 0.0, 0.98)
        if random.random() < prob_matar:
            vitima.morrer("assassinato")
            self.n_assassinatos += 1
            self.fome = limitar(self.fome - RECUPERA_FOME_POS_ATAQUE, 0.0, FOME_MAX)
            self.ambiente.registrar_assassinato(self, vitima)
        else:
            vitima.energia = limitar(vitima.energia - 26.0, 0.0, 800.0)
            vitima.estresse = limitar(vitima.estresse + 20.0, 0.0, 800.0)
            self.estresse = limitar(self.estresse + 6.0, 0.0, 800.0)
            self.ambiente.registrar_ataque(self, vitima)
        return True

    def morrer(self, motivo="desconhecido"):
        if not self.vivo:
            return
        self.vivo = False
        self.ambiente.registrar_morte(self, motivo)

    def renderizar(self, tela):
        if not self.vivo:
            cor = COR_MORTO
        else:
            if self.sexo == 'M':
                cor = COR_MACHO_JUV if self.juvenil else COR_MACHO
            else:
                cor = COR_FEMEA_JUV if self.juvenil else COR_FEMEA
            if self.fome >= 85:
                cor = tuple(limitar(int(c * 0.6 + COR_TINTA_ESTRESSE[i] * 0.4), 0, 255) for i, c in enumerate(cor))
        pygame.draw.circle(tela, cor, (int(self.x), int(self.y)), int(self.raio))

# ---------------------------
# Ambiente (controle)
# ---------------------------
class Ambiente:
    def __init__(self):
        self.ratos = []
        self.comidas = []
        self.inicio = agora()
        self.ultimo_snapshot = agora()
        self.total_nascimentos = 0
        self.total_mortes = 0
        self.total_ataques = 0
        self.total_assassinatos = 0
        self.total_comidas = 0
        # gerar fontes de comida fixas
        for _ in range(FONTES_COMIDA_INICIAIS):
            x = random.randint(20, LARGURA - 20)
            y = random.randint(20, ALTURA - 20)
            self.comidas.append(FonteComida(x, y))
        # criar ratos iniciais equilibrados
        for i in range(RATOS_INICIAIS):
            sexo = 'M' if i < MACHOS_INICIAIS else 'F'
            x = random.randint(60, LARGURA - 60)
            y = random.randint(60, ALTURA - 60)
            r = Rato(x, y, sexo, self, juvenil=False)
            r.fome = random.uniform(5, 35)
            r.recalcular_parametros()
            self.ratos.append(r)
        # cabeçalho log
        with open(ARQUIVO_LOG, "a") as f:
            f.write("\n--- Simulação iniciada em {} ---\n".format(datetime.now().isoformat()))

    # gerenciamento
    def adicionar_rato(self, rato):
        self.ratos.append(rato)
        self.total_nascimentos += 1

    def comidas_disponiveis(self):
        return sum(1 for c in self.comidas if c.disponivel)

    def comida_por_rato(self):
        vivos = max(1, sum(1 for r in self.ratos if r.vivo))
        return self.comidas_disponiveis() / vivos

    def encontrar_comida_mais_proxima(self, x, y, maxdist=9999):
        melhor = None
        dmelhor = 1e9
        for c in self.comidas:
            if not c.disponivel:
                continue
            d = distancia((x, y), (c.x, c.y))
            if d < dmelhor and d <= maxdist:
                dmelhor = d
                melhor = c
        return melhor

    def vizinhos_dentro(self, rato, raio):
        return [r for r in self.ratos if r is not rato and r.vivo and distancia((r.x, r.y), (rato.x, rato.y)) <= raio]

    def contar_vizinhos_vivos(self, rato, raio):
        return len(self.vizinhos_dentro(rato, raio))

    def encontrar_parceiro_proximo(self, rato, raio):
        melhor = None
        dmelhor = 1e9
        for r in self.ratos:
            if r is rato or not r.vivo:
                continue
            if r.sexo == rato.sexo:
                continue
            if not r.adulto():
                continue
            d = distancia((r.x, r.y), (rato.x, rato.y))
            if d <= raio and d < dmelhor:
                melhor = r
                dmelhor = d
        return melhor

    def encontrar_vizinho_vulneravel(self, rato, raio):
        candidatos = []
        for r in self.ratos:
            if r is rato or not r.vivo:
                continue
            d = distancia((r.x, r.y), (rato.x, rato.y))
            if d <= raio:
                prioridade = (r.energia - r.fome)  # menor -> mais vulneravel
                candidatos.append((prioridade, d, r))
        if not candidatos:
            return None
        candidatos.sort(key=lambda t: (t[0], t[1]))
        return candidatos[0][2]

    # registros
    def registrar_evento_comida(self, rato):
        self.total_comidas += 1
        with open(ARQUIVO_LOG, "a") as f:
            f.write(f"{datetime.now().isoformat()} | COMIDA por {rato.nome} t={int(agora()-self.inicio)}s\n")

    def registrar_repro(self, pai, mae, count):
        with open(ARQUIVO_LOG, "a") as f:
            f.write(f"{datetime.now().isoformat()} | REPRO pai={pai.nome} mae={mae.nome} qtd={count} t={int(agora()-self.inicio)}s\n")

    def registrar_morte(self, rato, motivo):
        self.total_mortes += 1
        with open(ARQUIVO_LOG, "a") as f:
            f.write(f"{datetime.now().isoformat()} | MORTE nome={rato.nome} motivo={motivo} t={int(agora()-self.inicio)}s\n")

    def registrar_ataque(self, atacante, vitima):
        self.total_ataques += 1
        with open(ARQUIVO_LOG, "a") as f:
            f.write(f"{datetime.now().isoformat()} | ATAQUE atq={atacante.nome} vit={vitima.nome} t={int(agora()-self.inicio)}s\n")

    def registrar_assassinato(self, atacante, vitima):
        self.total_assassinatos += 1
        with open(ARQUIVO_LOG, "a") as f:
            f.write(f"{datetime.now().isoformat()} | ASSASSINATO atq={atacante.nome} vit={vitima.nome} t={int(agora()-self.inicio)}s\n")

    # passo principal
    def passo(self, dt):
        # respawn comidas
        for c in self.comidas:
            c.tentar_respawn()
        # passo dos ratos
        for r in list(self.ratos):
            r.passo(dt)
        # snapshot periódico
        if agora() - self.ultimo_snapshot >= 5.0:
            self.snapshot()
            self.ultimo_snapshot = agora()

    def snapshot(self):
        vivos = sum(1 for r in self.ratos if r.vivo)
        machos = sum(1 for r in self.ratos if r.vivo and r.sexo == 'M')
        femeas = sum(1 for r in self.ratos if r.vivo and r.sexo == 'F')
        juv_m = sum(1 for r in self.ratos if r.vivo and r.juvenil and r.sexo == 'M')
        juv_f = sum(1 for r in self.ratos if r.vivo and r.juvenil and r.sexo == 'F')
        media_fome = sum(r.fome for r in self.ratos if r.vivo) / max(1, vivos)
        with open(ARQUIVO_LOG, "a") as f:
            f.write(f"{datetime.now().isoformat()} | SNAP t={int(agora()-self.inicio)}s pop={vivos} M={machos} F={femeas} juvM={juv_m} juvF={juv_f} media_fome={media_fome:.1f} comidas_disp={self.comidas_disponiveis()}\n")

# ---------------------------
# Interface / Simulador (Pygame)
# ---------------------------
class Simulador:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Universo 1 - Simulação [1.6]")
        self.tela = pygame.display.set_mode((LARGURA, ALTURA))
        self.relogio = pygame.time.Clock()
        self.ambiente = Ambiente()
        self.rodando = True
        self.pausado = False
        self.mostrar_comida = True
        self.fullscreen = False
        self.fonte = pygame.font.SysFont("Consolas", 18)
        self.peq = pygame.font.SysFont("Consolas", 14)
        self.btn_rect = pygame.Rect(LARGURA - 180, 12, 170, 30)
        self.hover_target = None

    def alternar_fullscreen(self):
        self.fullscreen = not self.fullscreen
        if self.fullscreen:
            self.tela = pygame.display.set_mode((LARGURA, ALTURA), pygame.FULLSCREEN)
        else:
            self.tela = pygame.display.set_mode((LARGURA, ALTURA))

    def atualizar_hover(self, pos):
        mx, my = pos
        melhor = None
        dmelhor = 1e9
        for r in self.ambiente.ratos:
            if not r.vivo:
                continue
            d = distancia((mx, my), (r.x, r.y))
            if d < dmelhor and d <= 14:
                melhor = r
                dmelhor = d
        self.hover_target = melhor

    def tratar_eventos(self):
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                self.rodando = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_SPACE:
                    self.pausado = not self.pausado
                elif ev.key == pygame.K_F11:
                    self.alternar_fullscreen()
                elif ev.key == pygame.K_f:
                    self.mostrar_comida = not self.mostrar_comida
                elif ev.key == pygame.K_q:
                    self.rodando = False
            elif ev.type == pygame.MOUSEBUTTONDOWN:
                if ev.button == 1:
                    mx, my = ev.pos
                    if self.btn_rect.collidepoint(mx, my):
                        self.alternar_fullscreen()
            elif ev.type == pygame.MOUSEMOTION:
                self.atualizar_hover(ev.pos)

    def desenhar_hud(self):
        pygame.draw.rect(self.tela, COR_HUD_BG, (8, 8, 820, 120), border_radius=6)
        vivos = sum(1 for r in self.ambiente.ratos if r.vivo)
        machos = sum(1 for r in self.ambiente.ratos if r.vivo and r.sexo == 'M')
        femeas = sum(1 for r in self.ambiente.ratos if r.vivo and r.sexo == 'F')
        juv_m = sum(1 for r in self.ambiente.ratos if r.vivo and r.juvenil and r.sexo == 'M')
        juv_f = sum(1 for r in self.ambiente.ratos if r.vivo and r.juvenil and r.sexo == 'F')
        media_fome = sum(r.fome for r in self.ambiente.ratos if r.vivo) / max(1, vivos)
        comidas_disp = self.ambiente.comidas_disponiveis()
        linhas = [
            f"População: {vivos}   Machos: {machos}   Fêmeas: {femeas}",
            f"Filhotes M: {juv_m}   Filhotes F: {juv_f}   Comida disp.: {comidas_disp}/{FONTES_COMIDA_INICIAIS}",
            f"Fome média (0..120, 100 = muito faminto): {media_fome:.1f}   Assassinatos: {self.ambiente.total_assassinatos}",
            f"Nascimentos: {self.ambiente.total_nascimentos}   Mortes: {self.ambiente.total_mortes}   Ataques: {self.ambiente.total_ataques}"
        ]
        for i, l in enumerate(linhas):
            txt = self.fonte.render(l, True, COR_TEXTO)
            self.tela.blit(txt, (14, 12 + i * 26))
        # botão fullscreen
        cor_btn = COR_BTN_ATIVO if self.fullscreen else COR_BTN
        pygame.draw.rect(self.tela, cor_btn, self.btn_rect, border_radius=6)
        tt = self.peq.render("Tela cheia (F11)", True, COR_TEXTO)
        self.tela.blit(tt, (self.btn_rect.x + 12, self.btn_rect.y + 6))

    def desenhar_comida(self):
        for c in self.ambiente.comidas:
            if c.disponivel:
                pygame.draw.circle(self.tela, COR_COMIDA, (int(c.x), int(c.y)), 3)

    def desenhar_ratos(self):
        for r in self.ambiente.ratos:
            r.renderizar(self.tela)

    def desenhar_tooltip(self):
        if not self.hover_target:
            return
        r = self.hover_target
        linhas = [
            f"Nome: {r.nome}",
            f"Sexo: {'Macho' if r.sexo=='M' else 'Fêmea'} {'(Juv)' if r.juvenil else ''}",
            f"Idade: {int(r.idade_seg)}s",
            f"Fome: {r.fome:.1f}",
            f"Energia: {r.energia:.1f}   Estresse: {r.estresse:.1f}",
            "DNA:"
        ]
        for g in NOMES_GENES:
            linhas.append(f"  {g:14s}: {r.dna[g]:+.2f}")
        largura = 340
        altura = 20 * (len(linhas) + 1)
        bx = 14
        by = ALTURA - altura - 12
        pygame.draw.rect(self.tela, (20, 20, 28), (bx, by, largura, altura), border_radius=6)
        for i, l in enumerate(linhas):
            txt = self.peq.render(l, True, COR_TEXTO)
            self.tela.blit(txt, (bx + 8, by + 6 + i * 18))

    def run(self):
        prev = agora()
        while self.rodando:
            dt = self.relogio.tick(FPS) / 1.0
            self.tratar_eventos()
            if not self.pausado:
                cur = agora()
                seg = cur - prev
                prev = cur
                self.ambiente.passo(seg)
            # desenhar
            self.tela.fill(COR_FUNDO)
            if self.mostrar_comida:
                self.desenhar_comida()
            self.desenhar_ratos()
            self.desenhar_hud()
            self.desenhar_tooltip()
            pygame.display.flip()
        pygame.quit()

# ---------------------------
# Entrypoint
# ---------------------------
if __name__ == "__main__":
    print("Iniciando Universo 1 - Simulação [1.6]  (SPACE pausa/resume | F11 tela cheia | F toggla comida | Q sai)")
    sim = Simulador()
    sim.run()
    print("Simulação encerrada. Log em", os.path.abspath(ARQUIVO_LOG))
