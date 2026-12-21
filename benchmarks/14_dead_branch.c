// 守卫 x > 5 && x < 3 不可满足，分支内的除法不可达，不应报出任何检查。
int main(int x) {
  if (x > 5 && x < 3) {
    return 10 / x;
  }
  return 0;
}
